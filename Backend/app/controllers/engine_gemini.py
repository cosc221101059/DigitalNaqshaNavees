"""
Gemini-powered floor-plan engine.

Two-stage pipeline:
    1. **Plan** — natural language requirements → structured JSON layout
       (Gemini 2.5 Pro with `response_schema` for guaranteed shape).
    2. **Render** — JSON layout → blueprint image
       (Nano Banana Pro / `gemini-3-pro-image-preview`).

Endpoints are mounted under ``/api/engine-gemini`` and are *additive* —
they do not interfere with the existing FLUX-based engine.
"""

from __future__ import annotations

import io
import json
import math
import shutil
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import get_current_user
from app.database import get_db
from app.models.engine import GeneratedLayout, PlotInput, RoomRequirement

router = APIRouter(prefix="/api/engine-gemini", tags=["engine-gemini"])
# (reload-nonce: 13)

OUTPUT_DIR = Path(__file__).resolve().parents[2] / "generated"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
BUCKET_DIR = Path(__file__).resolve().parents[2] / "bucket" / "generated_layouts"
BUCKET_DIR.mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------------------
# Request / response shapes
# ---------------------------------------------------------------------------

class GeminiLayoutRequest(BaseModel):
    plot_width: float = Field(default=30, gt=0)
    plot_length: float = Field(default=60, gt=0)
    use_grid: bool = False
    grid_width: Optional[int] = Field(default=None, ge=3, le=14)
    grid_height: Optional[int] = Field(default=None, ge=3, le=14)
    floors: int = Field(default=1, ge=1, le=5)
    bedrooms: int = Field(default=2, ge=0, le=20)
    master_suites: int = Field(default=1, ge=0, le=10)
    bathrooms: int = Field(default=2, ge=0, le=20)
    living_areas: int = Field(default=1, ge=0, le=10)
    kitchens: int = Field(default=1, ge=0, le=10)
    dining_rooms: int = Field(default=0, ge=0, le=10)
    store_rooms: int = Field(default=0, ge=0, le=10)
    open_concept: bool = False
    lawn: bool = False
    garage: bool = False
    terrace: bool = False
    prayer_room: bool = False
    servant_quarter: bool = False
    front_yard: bool = False
    style: str = "modern"
    notes: str = ""


class JsonOnlyRequest(GeminiLayoutRequest):
    pass


class ImageOnlyRequest(BaseModel):
    plan_json: Dict[str, Any]
    style: str = "modern"
    notes: str = ""


class SaveGeminiLayoutRequest(BaseModel):
    plot_width: float
    plot_length: float
    master_suites: int = 0
    bedrooms: int = 0
    bathrooms: int = 0
    living_areas: int = 0
    kitchens: int = 0
    dining_rooms: int = 0
    store_rooms: int = 0
    garage: bool = False
    lawn: bool = False
    prayer_room: bool = False
    servant_quarter: bool = False
    image_filename: str
    generation_time: float = 0.0
    status: str = "generated"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _require_client():
    """Lazily import google.genai so the rest of the API works even if the
    package isn't available, and return a configured client. Raises 400 with a
    user-friendly message when the API key is missing."""
    api_key = (settings.GEMINI_API_KEY or "").strip()
    if not api_key:
        raise HTTPException(
            status_code=400,
            detail=(
                "GEMINI_API_KEY is not set. Add it to Backend/.env "
                "(get a key from https://aistudio.google.com/apikey)."
            ),
        )
    try:
        from google import genai  # type: ignore
    except ImportError as exc:
        raise HTTPException(
            status_code=500,
            detail=f"google-genai package not installed: {exc}",
        )
    return genai.Client(api_key=api_key)


def _wrap_gemini_call(callable_, stage: str, model: str):
    """Run a callable that hits Gemini and translate API errors into FastAPI
    HTTPExceptions with friendly messages."""
    try:
        return callable_()
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 — re-raised as HTTPException below
        text = str(exc)
        if "RESOURCE_EXHAUSTED" in text or " 429 " in text or text.strip().startswith("429"):
            # `limit: 0` means there is NO free-tier quota for the model on this
            # key — billing must be enabled. Other quota errors are rate-limits
            # that resolve by waiting.
            zero_quota = "limit: 0" in text or "limit:0" in text
            if zero_quota:
                hint = (
                    " This model has no free-tier quota on your API key — "
                    "billing must be enabled. Steps: "
                    "(1) open https://console.cloud.google.com/billing/linkedaccount "
                    "and link your GCP free-trial billing account to the project "
                    "that owns this API key; "
                    "(2) confirm at https://aistudio.google.com/apikey that the "
                    "key shows a paid plan; "
                    "(3) retry. (Free-trial credit covers it.)"
                )
            else:
                hint = (
                    " You hit the per-minute or daily free-tier rate limit. "
                    "Wait a moment and retry, or enable billing for higher limits."
                )
            raise HTTPException(
                status_code=429,
                detail=f"Gemini quota exceeded for {stage} model `{model}`.{hint}",
            )
        if "PERMISSION_DENIED" in text or "403" in text:
            raise HTTPException(
                status_code=403,
                detail=f"Gemini denied access to `{model}`. The API key may not be allowed to use this model. Try switching to `gemini-2.5-flash` / `gemini-2.5-flash-image-preview` in .env.",
            )
        if "INVALID_ARGUMENT" in text or "400" in text:
            raise HTTPException(
                status_code=502,
                detail=f"Gemini rejected the {stage} request for `{model}`: {text[:300]}",
            )
        raise HTTPException(
            status_code=502,
            detail=f"Gemini call failed during {stage}: {text[:300]}",
        )


def _expand(label: str, count: int) -> List[str]:
    if count <= 0:
        return []
    if count == 1:
        return [label]
    return [f"{label} {i}" for i in range(1, count + 1)]


def _auto_grid(plot_width: float, plot_length: float) -> tuple[int, int]:
    """Pick a planning grid from plot size when the user did not set one."""
    area = max(1.0, plot_width * plot_length)
    target_cells = max(36, min(96, int(area / 40)))
    ratio = plot_width / max(plot_length, 1.0)
    gw = max(6, min(14, round(math.sqrt(target_cells * ratio))))
    gh = max(6, min(14, round(math.sqrt(target_cells / max(ratio, 0.25)))))
    while gw * gh < target_cells * 0.9 and gw < 14 and gh < 14:
        if gw <= gh:
            gw += 1
        else:
            gh += 1
    return gw, gh


def _min_grid_dims(data: GeminiLayoutRequest) -> tuple[int, int]:
    """Minimum grid so each room can occupy ~2–4 cells without stacking on 6×6."""
    n = (
        data.master_suites * 3
        + data.bedrooms * 2
        + max(0, data.bathrooms - data.master_suites)
        + data.living_areas * 3
        + data.kitchens * 2
        + data.dining_rooms * 2
        + data.store_rooms
        + 2  # foyer + hallway buffer
        + (3 if data.garage else 0)
        + (2 if data.lawn else 0)
        + (2 if data.terrace else 0)
    )
    min_cells = max(36, int(n * 2.8))
    ratio = data.plot_width / max(data.plot_length, 1.0)
    gh = max(6, min(14, round(math.sqrt(min_cells / max(ratio, 0.3)))))
    gw = max(6, min(14, round(min_cells / max(gh, 1))))
    while gw * gh < min_cells and gw < 14 and gh < 14:
        if gw <= gh:
            gw += 1
        else:
            gh += 1
    return gw, gh


def _effective_request(data: GeminiLayoutRequest) -> GeminiLayoutRequest:
    """Apply grid settings; bump small manual grids up to fit room count."""
    out = data.model_copy()
    min_gw, min_gh = _min_grid_dims(out)
    if out.use_grid:
        out.grid_width = max(out.grid_width or 6, min_gw)
        out.grid_height = max(out.grid_height or 6, min_gh)
    else:
        gw, gh = _auto_grid(out.plot_width, out.plot_length)
        out.grid_width = max(gw, min_gw)
        out.grid_height = max(gh, min_gh)
    return out


def _build_requirements_prompt(data: GeminiLayoutRequest) -> str:
    """Build a comprehensive architectural prompt for Gemini to generate
    an intelligent, realistic floor plan layout JSON.

    Includes a concrete few-shot example and explicit placement strategy
    so Gemini understands spatial relationships, not just abstract rules."""
    data = _effective_request(data)
    gw, gh = data.grid_width, data.grid_height
    plot_area = round(data.plot_width * data.plot_length, 1)
    pub_zone_end = max(3, gh // 2)
    priv_zone_start = pub_zone_end + 1

    # ── Room list ────────────────────────────────────────────────────────
    room_lines: List[str] = []
    if data.master_suites:
        room_lines.append(
            f"{data.master_suites}× Master Suite — each is a PAIR placed together:\n"
            f"        • 1 Master Bedroom (type=\"Master Bedroom\", id=master_bedroom_N, label=MBRN) — at least 3×2 cells\n"
            f"        • 1 Ensuite Bathroom (type=\"Bathroom\", id=ensuite_N, label=ENSN) — exactly 1×2 or 2×1 cells\n"
            f"        The ensuite MUST share exactly one wall with its master bedroom.\n"
            f"        The ensuite MUST NOT touch any other room — surround it on the non-master sides with exterior wall or the master bedroom itself."
        )
    if data.bedrooms:
        room_lines.append(f"{data.bedrooms}× Regular Bedroom (type=\"Bedroom\", id=bedroom_N, label=BRN) — each 2×2 cells")
    standalone_baths = max(0, data.bathrooms - data.master_suites)
    if standalone_baths:
        room_lines.append(f"{standalone_baths}× Common Bathroom (type=\"Bathroom\", id=bath_N, label=BATHN) — each 1×2 cells, NOT ensuite")
    if data.living_areas:
        room_lines.append(f"{data.living_areas}× Living Room (type=\"Living Room\") — the LARGEST room, at least 3×2 or 2×3 cells")
    if data.kitchens:
        room_lines.append(f"{data.kitchens}× Kitchen (type=\"Kitchen\") — 2×2 cells, MUST be adjacent to Dining if present")
    if data.dining_rooms:
        room_lines.append(f"{data.dining_rooms}× Dining Room (type=\"Dining Room\") — 2×2 cells, adjacent to Kitchen")
    if data.store_rooms:
        room_lines.append(f"{data.store_rooms}× Store Room (type=\"Storage\") — 1×2 cells, near Kitchen or back of house")
    if data.prayer_room:
        room_lines.append("1× Prayer Room (type=\"Functional\") — 1×2 cells, quiet location")
    if data.servant_quarter:
        room_lines.append("1× Servant Quarter (type=\"Bedroom\") — small room near kitchen or back of house")

    extras: List[str] = []
    if data.garage:
        extras.append("Garage (type=\"Garage\") — 2×2 at BOTTOM-LEFT corner, touching y=1")
    if data.terrace:
        extras.append("Terrace (type=\"Outdoor\") — on exterior edge, top rows")
    if data.lawn:
        extras.append("Front Lawn (type=\"Outdoor\") — full width strip at y=1")
    if data.front_yard:
        extras.append("Front Yard (type=\"Outdoor\") — at the bottom")

    # ── Open concept instructions ────────────────────────────────────────
    if data.open_concept:
        layout_note = (
            "OPEN CONCEPT: Living Room, Dining Room, and Kitchen should form one continuous "
            "L-shape or wide rectangle. They share walls but use Openings (no doors) between them. "
            "The Living Room should be the largest portion, flowing directly from the Foyer."
        )
    else:
        layout_note = (
            "TRADITIONAL: Each room has its own walls and doors. "
            "Kitchen is separated from bedrooms by walls."
        )

    # ── Few-shot example ─────────────────────────────────────────────────
    example = (
        "\n═══ EXAMPLE (8×7 grid, 1 master suite + 1 bedroom + garage + open concept) ═══\n"
        "This shows CORRECT placement. Study it carefully:\n"
        "\n"
        "  Row 7 (top):    [  MBR1 (3×2)  ][ ENS1 (1×2) ][  BR1 (2×2)   ][ BATH1 ]\n"
        "  Row 6:          [  MBR1        ][ ENS1       ][  BR1         ][ BATH1 ]\n"
        "  Row 5:          [  KITCHEN(2×2)][DINING(2×2) ][  STORE(2×1)  ]        \n"
        "  Row 4:          [  KITCHEN     ][ DINING     ][  STORE       ]        \n"
        "  Row 3:          [                LIVING (5×2)                ]        \n"
        "  Row 2:          [                LIVING                     ]        \n"
        "  Row 1 (bottom): [ GARAGE(2×2) ][ FOYER(1×2) ][   LIVING continues   ]\n"
        "\n"
        "KEY OBSERVATIONS:\n"
        "  ✓ MBR1 is 3×2 (large) at top-left corner — ensuite_1 is 1×2 RIGHT NEXT to it\n"
        "  ✓ Ensuite only touches MBR1 on one side — it's on a corner so no other room touches it\n"
        "  ✓ BATH1 is far from ENS1 — separated by BR1 between them\n"
        "  ✓ Living is the LARGEST room (5×2+), stretching from foyer area upward\n"
        "  ✓ Kitchen + Dining are adjacent and between public/private zones\n"
        "  ✓ Garage is bottom-left corner, Foyer is next to it at bottom\n"
        "  ✓ Entry flow: ENTRY → FOYER → LIVING → rest of house\n"
    )

    # ── Master suite placement strategy ──────────────────────────────────
    master_strategy = ""
    if data.master_suites:
        master_strategy = (
            f"\n═══ MASTER SUITE PLACEMENT STRATEGY (CRITICAL — follow exactly) ═══\n"
            f"  Step 1: Place Master Bedroom in a CORNER of the private zone (rows {priv_zone_start}-{gh}).\n"
            f"          Use a corner so the ensuite can be tucked against exterior walls.\n"
            f"  Step 2: Place Ensuite Bathroom sharing ONE wall with the Master Bedroom.\n"
            f"          The ensuite should be on the side that faces an EXTERIOR wall,\n"
            f"          so it does NOT share any wall with another room.\n"
            f"  Step 3: Verify: the ensuite must touch ONLY the master bedroom — no hallway,\n"
            f"          no other bedroom, no kitchen, no dining on any side.\n"
            f"\n"
            f"  GOOD example (top-left corner):\n"
            f"    MBR1: x=1..3, y={gh-1}..{gh}   (3×2 cells)\n"
            f"    ENS1: x=4..4, y={gh-1}..{gh}   (1×2 cells, shares LEFT wall with MBR1)\n"
            f"    → ENS1's TOP and BOTTOM are exterior or same as MBR1 rows = ISOLATED ✓\n"
            f"\n"
            f"  BAD example (ensuite in the middle):\n"
            f"    MBR1: x=1..3, y=5..7   ENS1: x=4..4, y=5..6   BR1: x=4..6, y=7..7\n"
            f"    → ENS1 touches BR1 on the top wall = VIOLATION ✗\n"
        )

    return (
        f"You are an expert residential architect. Design a floor plan layout as structured JSON.\n"
        f"Output ONLY rooms — do NOT output doors, windows, or openings (they are auto-generated).\n\n"
        f"═══ PLOT ═══\n"
        f"  • {data.plot_width} ft wide × {data.plot_length} ft deep = {plot_area} sq ft\n"
        f"  • Grid: {gw} columns × {gh} rows (x: 1–{gw} left→right, y: 1–{gh} bottom→top)\n"
        f"  • Each room = rectangular grid_span {{x_start, y_start, x_end, y_end}}\n"
        f"  • NO overlaps. NO gaps larger than 2 cells.\n\n"
        f"═══ ROOMS REQUIRED ═══\n"
        + "".join(f"  • {line}\n" for line in room_lines)
        + (f"\n═══ EXTRAS ═══\n" + "".join(f"  • {e}\n" for e in extras) if extras else "")
        + f"\n═══ LAYOUT ═══\n  {layout_note}\n"
        + f"\n═══ MANDATORY ═══\n"
        f"  • 1× Foyer (type=\"Circulation\", id=foyer_1) — narrow corridor (1×2 or 2×1) at bottom, first after entry\n"
        + example
        + master_strategy
        + f"\n═══ ZONING (CRITICAL) ═══\n"
        f"  PUBLIC  ZONE (y=1 to {pub_zone_end}): Foyer, Living Room, Garage, Front Lawn\n"
        f"  UTILITY ZONE (y={pub_zone_end} to {priv_zone_start}): Kitchen, Dining, Store — transition layer\n"
        f"  PRIVATE ZONE (y={priv_zone_start} to {gh}): Master Suites, Bedrooms, Bathrooms\n"
        f"  → Living Room is the PUBLIC anchor: large, bottom-center, directly connected to Foyer\n"
        f"  → Kitchen and Dining sit between public and private zones as a buffer\n"
        f"  → Bedrooms and Master Suites go at the TOP of the grid for privacy\n\n"
        f"═══ SIZE RULES ═══\n"
        f"  • Living Room: LARGEST room — at least {max(2, gw//3)}×2 cells ({max(2, gw//3) * 2}+ cells total)\n"
        f"  • Master Bedroom: at least 3×2 cells (larger than any regular bedroom)\n"
        f"  • Regular Bedroom: 2×2 cells\n"
        f"  • Kitchen: 2×2 cells\n"
        f"  • Dining Room: 2×2 cells\n"
        f"  • Ensuite Bath: exactly 1×2 or 2×1 cells\n"
        f"  • Common Bath: 1×2 or 2×1 cells\n"
        f"  • Foyer: 1×2 or 2×1 (narrow corridor, NOT a big room)\n"
        f"  • ALL habitable rooms: at least 2 cells wide AND 2 cells tall\n"
        f"  • Aspect ratio ≤ 2:1 for all rooms\n"
        f"  • Use ≥85% of grid cells\n\n"
        f"═══ FORBIDDEN ═══\n"
        f"  ✗ Ensuite touching any room except its own master bedroom\n"
        f"  ✗ Two bathrooms sharing a wall\n"
        f"  ✗ Kitchen adjacent to any bedroom\n"
        f"  ✗ Bedroom opening directly into kitchen\n"
        f"  ✗ 1-cell-wide rooms longer than 2 cells (no 1×3, 1×4 slivers)\n"
        f"  ✗ Rooms outside grid bounds (x: 1-{gw}, y: 1-{gh})\n"
        f"  ✗ Isolated rooms unreachable from the foyer\n\n"
        f"═══ OUTPUT FORMAT ═══\n"
        f"  • snake_case ids: master_bedroom_1, ensuite_1, living_room_1, kitchen_1, bedroom_1, bath_1\n"
        f"  • UPPERCASE labels: MBR1, ENS1, LIVING, KITCHEN, BR1, BATH1, GARAGE, FOYER\n"
        f"  • Only output ROOMS — no doors, no windows (auto-generated server-side)\n"
    )


def _floor_plan_schema(grid_w: int, grid_h: int) -> Dict[str, Any]:
    """Open-API schema fed to Gemini's `response_schema` for guaranteed JSON.

    Note: `area_sqft`, `connects_to` and `cell_size_ft` are intentionally
    OPTIONAL — we compute them deterministically server-side from grid_span.
    Asking the LLM to fill them costs tokens and is unreliable.
    """
    return {
        "type": "OBJECT",
        "properties": {
            "image_id": {"type": "STRING"},
            "grid_dimensions": {
                "type": "OBJECT",
                "properties": {
                    "width": {"type": "INTEGER"},
                    "height": {"type": "INTEGER"},
                },
                "required": ["width", "height"],
            },
            "rooms_and_elements": {
                "type": "ARRAY",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "id": {"type": "STRING"},
                        "type": {
                            "type": "STRING",
                            "description": (
                                "One of: Bedroom, Master Bedroom, Bathroom, "
                                "Kitchen, Living Room, Dining Room, Circulation, "
                                "Outdoor, Garage, Storage, Functional, Door, "
                                "Window, Opening."
                            ),
                        },
                        "label": {"type": "STRING"},
                        "grid_span": {
                            "type": "OBJECT",
                            "properties": {
                                "x_start": {"type": "INTEGER", "minimum": 1, "maximum": grid_w},
                                "y_start": {"type": "INTEGER", "minimum": 1, "maximum": grid_h},
                                "x_end": {"type": "INTEGER", "minimum": 1, "maximum": grid_w},
                                "y_end": {"type": "INTEGER", "minimum": 1, "maximum": grid_h},
                            },
                            "required": ["x_start", "y_start", "x_end", "y_end"],
                        },
                        "opening_wall": {
                            "type": "STRING",
                            "description": "TOP, BOTTOM, LEFT, or RIGHT — only for Door/Window/Opening.",
                        },
                        "properties_json": {
                            "type": "STRING",
                            "description": "Tiny JSON of extras or empty string.",
                        },
                    },
                    "required": ["id", "type", "label", "grid_span"],
                },
            },
        },
        "required": ["image_id", "grid_dimensions", "rooms_and_elements"],
    }


def _share_wall(a: Dict[str, int], b: Dict[str, int]) -> bool:
    """Return True if rectangles a and b share at least one full unit of wall
    (i.e. they touch edge-to-edge but don't overlap)."""
    try:
        ax1, ay1, ax2, ay2 = int(a["x_start"]), int(a["y_start"]), int(a["x_end"]), int(a["y_end"])
        bx1, by1, bx2, by2 = int(b["x_start"]), int(b["y_start"]), int(b["x_end"]), int(b["y_end"])
    except (KeyError, TypeError, ValueError):
        return False
    if ax1 > ax2: ax1, ax2 = ax2, ax1
    if ay1 > ay2: ay1, ay2 = ay2, ay1
    if bx1 > bx2: bx1, bx2 = bx2, bx1
    if by1 > by2: by1, by2 = by2, by1
    horizontal_touch = (ay2 + 1 == by1 or by2 + 1 == ay1) and not (ax2 < bx1 or bx2 < ax1)
    vertical_touch = (ax2 + 1 == bx1 or bx2 + 1 == ax1) and not (ay2 < by1 or by2 < ay1)
    return horizontal_touch or vertical_touch


def _largest_free_rect(free_cells: set) -> Optional[tuple]:
    """Return (area, x1, y1, x2, y2) of the largest axis-aligned rectangle
    of cells inside `free_cells`, or None if the set is empty. Brute force
    over small grids is plenty fast."""
    if not free_cells:
        return None
    xs = sorted({c[0] for c in free_cells})
    ys = sorted({c[1] for c in free_cells})
    best = None
    for x1 in xs:
        for x2 in xs:
            if x2 < x1: continue
            for y1 in ys:
                for y2 in ys:
                    if y2 < y1: continue
                    rect = {(x, y) for x in range(x1, x2 + 1) for y in range(y1, y2 + 1)}
                    if rect.issubset(free_cells):
                        area = len(rect)
                        if best is None or area > best[0]:
                            best = (area, x1, y1, x2, y2)
    return best


def _resolve_overlaps(rooms: List[Dict[str, Any]], grid_w: int, grid_h: int) -> int:
    """Greedy overlap resolution. Smaller rooms claim their cells first
    (they're more constrained — bedrooms can't easily move, but a Garage's
    bounds are usually overstated by the LLM). Larger rooms then shrink
    to whichever rectangular sub-region is still free — first inside their
    original claim, falling back to any free rectangle on the grid.
    Returns count of rooms that were shrunk or relocated."""
    rooms_sorted = sorted(
        rooms,
        key=lambda r: len(_cells_of(r.get("grid_span") or {})),
    )
    occupied: Dict[tuple, str] = {}
    grid_cells = {(x, y) for x in range(1, grid_w + 1) for y in range(1, grid_h + 1)}
    shrunk = 0
    for room in rooms_sorted:
        gs = room.get("grid_span") or {}
        original_cells = _cells_of(gs)
        if not original_cells:
            continue
        in_bounds = original_cells & grid_cells
        free_in_claim = {c for c in in_bounds if c not in occupied}

        if free_in_claim == original_cells:
            for c in original_cells:
                occupied[c] = room.get("id")
            continue

        best = _largest_free_rect(free_in_claim)

        # Fallback: search anywhere on the grid for free space the same size
        # as the room's original (capped) area.
        if best is None or best[0] < min(2, len(original_cells)):
            anywhere_free = grid_cells - set(occupied.keys())
            best = _largest_free_rect(anywhere_free)

        if best:
            _, x1, y1, x2, y2 = best
            room["grid_span"] = {"x_start": x1, "y_start": y1, "x_end": x2, "y_end": y2}
            shrunk += 1
            for c in {(x, y) for x in range(x1, x2 + 1) for y in range(y1, y2 + 1)}:
                occupied[c] = room.get("id")
    return shrunk


def _span(x1: int, y1: int, x2: int, y2: int) -> Dict[str, int]:
    return {"x_start": x1, "y_start": y1, "x_end": x2, "y_end": y2}


def _room(
    rid: str,
    rtype: str,
    label: str,
    x1: int,
    y1: int,
    x2: int,
    y2: int,
) -> Dict[str, Any]:
    return {"id": rid, "type": rtype, "label": label, "grid_span": _span(x1, y1, x2, y2)}


def _build_deterministic_plan(data: GeminiLayoutRequest) -> Dict[str, Any]:
    """Place rooms in non-overlapping zones — no LLM grid guessing."""
    data = _effective_request(data)
    gw, gh = data.grid_width, data.grid_height
    elements: List[Dict[str, Any]] = []

    # --- Band 1 (bottom): entry, garage, optional front lawn strip ----------
    y_entry = 1
    x_cursor = 1
    if data.lawn:
        lawn_w = min(gw - 2, max(2, gw // 2))
        elements.append(_room("front_lawn", "Outdoor", "LAWN", 1, y_entry, lawn_w, y_entry))
        x_cursor = lawn_w + 1

    foyer_w = min(2, max(1, gw // 4))
    elements.append(_room("foyer", "Circulation", "FOYER", x_cursor, y_entry, x_cursor + foyer_w - 1, y_entry))
    x_cursor += foyer_w

    if data.garage:
        g_w = min(3, max(2, gw // 3))
        elements.append(_room("garage", "Garage", "GARAGE", gw - g_w + 1, y_entry, gw, y_entry))

    # --- Band 2 (middle): public rooms --------------------------------------
    y_pub = 2 if data.garage else 2
    pub_h = max(2, (gh - 3) // 2)
    y_pub_end = min(gh - 3, y_pub + pub_h - 1)

    pub_w = gw
    if data.open_concept and data.living_areas and data.kitchens:
        # One large L-shaped public zone: living left, kitchen+dining right
        lw = max(2, pub_w * 2 // 3)
        if data.living_areas:
            elements.append(_room("living_room", "Living Room", "LIVING", 1, y_pub, lw, y_pub_end))
        rx = lw + 1
        if data.kitchens:
            kw = pub_w - lw
            kh = max(1, (y_pub_end - y_pub + 1) // 2)
            elements.append(_room("kitchen", "Kitchen", "KITCHEN", rx, y_pub, pub_w, y_pub + kh - 1))
            if data.dining_rooms:
                elements.append(
                    _room("dining_room", "Dining Room", "DINING", rx, y_pub + kh, pub_w, y_pub_end)
                )
        elif data.dining_rooms:
            elements.append(_room("dining_room", "Dining Room", "DINING", rx, y_pub, pub_w, y_pub_end))
    else:
        cols: List[Dict[str, Any]] = []
        if data.living_areas:
            cols.append(("living_room", "Living Room", "LIVING", max(2, pub_w // 2)))
        if data.kitchens:
            cols.append(("kitchen", "Kitchen", "KITCHEN", max(2, pub_w // 3)))
        if data.dining_rooms:
            cols.append(("dining_room", "Dining Room", "DINING", max(2, pub_w // 3)))
        if not cols and data.living_areas == 0:
            cols.append(("living_room", "Living Room", "LIVING", max(2, pub_w // 2)))
        x = 1
        for rid, rtype, label, cw in cols:
            cw = min(cw, pub_w - x + 1)
            if x > pub_w:
                break
            elements.append(_room(rid, rtype, label, x, y_pub, x + cw - 1, y_pub_end))
            x += cw

    # --- Band 3 (top): bedrooms & baths -------------------------------------
    y_priv = y_pub_end + 1
    priv_h = gh - y_priv + 1
    if priv_h < 2:
        y_priv = max(1, gh - 2)
        priv_h = gh - y_priv + 1

    priv_slots: List[tuple] = []
    for i in range(1, data.master_suites + 1):
        priv_slots.append((f"master_bedroom_{i}", "Master Bedroom", f"MBR{i}", 3))
        priv_slots.append((f"ensuite_{i}", "Bathroom", f"ENS{i}", 1))
    for i in range(1, data.bedrooms + 1):
        priv_slots.append((f"bedroom_{i}", "Bedroom", f"BR{i}", 2))
    extra_baths = max(0, data.bathrooms - data.master_suites)
    for i in range(1, extra_baths + 1):
        priv_slots.append((f"bath_{i}", "Bathroom", f"BATH{i}", 1))
    if data.store_rooms:
        # Place store beside kitchen when possible (band 2 right column)
        k = next((e for e in elements if e.get("id") == "kitchen"), None)
        if k:
            gs = k["grid_span"]
            sx = min(gw, int(gs["x_end"]) + 1)
            if sx <= gw:
                elements.append(_room("store_room", "Storage", "STORE", sx, int(gs["y_start"]), min(gw, sx), int(gs["y_end"])))
            else:
                priv_slots.append(("store_room", "Storage", "STORE", 1))
        else:
            priv_slots.append(("store_room", "Storage", "STORE", 1))
    if data.terrace:
        priv_slots.append(("terrace", "Outdoor", "TERRACE", 2))

    col_w = max(2, gw // max(1, min(len(priv_slots), gw // 2)))
    x = 1
    for spec in priv_slots:
        rid, rtype, label, min_cells = spec
        w = min(col_w, max(1, min(3, gw - x + 1)))
        h = min(priv_h, max(1, min(2, (min_cells + w - 1) // w)))
        if x + w - 1 > gw:
            x = 1
            y_priv = min(gh, y_priv + h)
            h = min(priv_h, max(1, gh - y_priv + 1))
        if y_priv > gh:
            break
        elements.append(_room(rid, rtype, label, x, y_priv, x + w - 1, min(gh, y_priv + h - 1)))
        x += w
        if x > gw:
            x = 1
            y_priv += h

    cell_size = round(data.plot_width / max(1, gw), 2)
    return {
        "image_id": "floorplan_det",
        "grid_dimensions": {"width": gw, "height": gh, "cell_size_ft": cell_size},
        "plot_area_sqft": round(data.plot_width * data.plot_length, 1),
        "rooms_and_elements": elements,
        "layout_source": "deterministic",
    }


def _exterior_wall_for_cell(x: int, y: int, gw: int, gh: int) -> Optional[str]:
    if y == 1:
        return "BOTTOM"
    if y == gh:
        return "TOP"
    if x == 1:
        return "LEFT"
    if x == gw:
        return "RIGHT"
    return None


def _inject_openings(plan: Dict[str, Any], gw: int, gh: int) -> None:
    """Add a small set of doors/windows on walls — never overlapping room cells."""
    elements = plan.get("rooms_and_elements") or []
    rooms = [e for e in elements if e.get("type") not in ELEMENT_TYPES]
    openings: List[Dict[str, Any]] = []

    # Main entry on foyer (bottom edge)
    foyer = next((r for r in rooms if r.get("type") == "Circulation"), None)
    if foyer:
        gs = foyer["grid_span"]
        fx = int(gs["x_start"])
        openings.append({
            "id": "main_entry",
            "type": "Door",
            "label": "ENTRY",
            "grid_span": _span(fx, int(gs["y_start"]), fx, int(gs["y_start"])),
            "opening_wall": "BOTTOM",
        })

    # One door between each pair of adjacent rooms (shared wall midpoint)
    seen_pairs: set = set()
    for a in rooms:
        for b in rooms:
            if a is b:
                continue
            aid, bid = a.get("id"), b.get("id")
            if not aid or not bid:
                continue
            key = tuple(sorted((aid, bid)))
            if key in seen_pairs:
                continue
            if not _share_wall(a.get("grid_span") or {}, b.get("grid_span") or {}):
                continue
            seen_pairs.add(key)
            ag, bg = a["grid_span"], b["grid_span"]
            ax1, ay1 = int(ag["x_start"]), int(ag["y_start"])
            ax2, ay2 = int(ag["x_end"]), int(ag["y_end"])
            bx1, by1 = int(bg["x_start"]), int(bg["y_start"])
            bx2, by2 = int(bg["x_end"]), int(bg["y_end"])
            # Door on shared edge (one cell)
            if ay2 + 1 == by1 or by2 + 1 == ay1:
                dx = max(ax1, bx1)
                dy = min(ay2, by1) if ay2 + 1 == by1 else min(by2, ay1)
                openings.append({
                    "id": f"door_{aid}_{bid}"[:40],
                    "type": "Door",
                    "label": "DR",
                    "grid_span": _span(dx, dy, dx, dy),
                    "opening_wall": "TOP" if ay2 < by1 else "BOTTOM",
                    "connects_to": [aid, bid],
                })
            elif ax2 + 1 == bx1 or bx2 + 1 == ax1:
                dx = min(ax2, bx1) if ax2 < bx1 else min(bx2, ax1)
                dy = max(ay1, by1)
                openings.append({
                    "id": f"door_{aid}_{bid}"[:40],
                    "type": "Door",
                    "label": "DR",
                    "grid_span": _span(dx, dy, dx, dy),
                    "opening_wall": "RIGHT" if ax2 < bx1 else "LEFT",
                    "connects_to": [aid, bid],
                })
            if len(openings) > 14:
                break
        if len(openings) > 14:
            break

    # One window per habitable room on an exterior edge
    for r in rooms:
        if r.get("type") in ("Outdoor",):
            continue
        gs = r.get("grid_span") or {}
        try:
            x1, y1 = int(gs["x_start"]), int(gs["y_start"])
            x2, y2 = int(gs["x_end"]), int(gs["y_end"])
        except (KeyError, TypeError, ValueError):
            continue
        wall = None
        wx, wy = x1, y1
        if y1 == 1:
            wall, wx, wy = "BOTTOM", (x1 + x2) // 2, y1
        elif y2 == gh:
            wall, wx, wy = "TOP", (x1 + x2) // 2, y2
        elif x1 == 1:
            wall, wx, wy = "LEFT", x1, (y1 + y2) // 2
        elif x2 == gw:
            wall, wx, wy = "RIGHT", x2, (y1 + y2) // 2
        if wall:
            openings.append({
                "id": f"window_{r.get('id')}"[:40],
                "type": "Window",
                "label": "WIN",
                "grid_span": _span(wx, wy, wx, wy),
                "opening_wall": wall,
            })

    plan["rooms_and_elements"] = elements + openings


def _normalize_plan(plan: Dict[str, Any], data: Optional[GeminiLayoutRequest] = None) -> Dict[str, Any]:
    """Clean up Gemini's response and *deterministically* fill in the fields
    Gemini frequently forgets (areas, cell size, room↔room connections)."""
    elements = plan.get("rooms_and_elements") or []

    # --- grid + plot area (compute from request when missing) -------------
    grid = plan.get("grid_dimensions") or {}
    if data is not None:
        grid_w = int(grid.get("width") or data.grid_width)
        grid_h = int(grid.get("height") or data.grid_height)
        cell_area_sqft = (data.plot_width * data.plot_length) / max(1, grid_w * grid_h)
        cell_size_ft = round(data.plot_width / max(1, grid_w), 2)
        plan["grid_dimensions"] = {"width": grid_w, "height": grid_h, "cell_size_ft": cell_size_ft}
        plan["plot_area_sqft"] = round(data.plot_width * data.plot_length, 1)
    else:
        grid_w = int(grid.get("width") or 6)
        grid_h = int(grid.get("height") or 6)
        cell_area_sqft = float(plan.get("plot_area_sqft") or 0) / max(1, grid_w * grid_h)

    cleaned: List[Dict[str, Any]] = []
    for el in elements:
        if not isinstance(el, dict):
            continue
        item = dict(el)

        raw_props = item.pop("properties_json", "") or ""
        if raw_props:
            try:
                item["properties"] = json.loads(raw_props)
            except (TypeError, ValueError):
                item["properties"] = {"raw": raw_props}

        # Strip empty optional fields for prettier output
        for key in ("opening_wall", "note"):
            if key in item and not item[key]:
                item.pop(key, None)
        cleaned.append(item)

    # Drop LLM doors/windows — we add a minimal set after layout is fixed
    cleaned = [el for el in cleaned if el.get("type") not in ELEMENT_TYPES]

    # --- resolve any room/room overlaps before computing areas ------------
    rooms_for_resolve = [el for el in cleaned if el.get("type") not in ELEMENT_TYPES]
    if rooms_for_resolve:
        _resolve_overlaps(rooms_for_resolve, grid_w, grid_h)

    plan["rooms_and_elements"] = cleaned
    if data is not None:
        _inject_openings(plan, grid_w, grid_h)
        cleaned = plan.get("rooms_and_elements") or cleaned

    # --- recompute area_sqft from final (non-overlapping) grid_span -------
    for item in cleaned:
        if item.get("type") in ELEMENT_TYPES:
            continue
        cells = len(_cells_of(item.get("grid_span") or {}))
        item["area_sqft"] = round(cells * cell_area_sqft, 1)

    # --- derive connects_to from spatial adjacency + Door elements --------
    # For each room A, neighbour set = rooms whose wall touches A AND there's a
    # Door/Opening element straddling that shared edge.
    rooms = [el for el in cleaned if el.get("type") not in ELEMENT_TYPES]
    openings = [el for el in cleaned if el.get("type") in ("Door", "Opening")]

    def _opening_between(a: Dict, b: Dict) -> bool:
        """Is there a Door/Opening element that lies on the shared edge of a/b?"""
        for op in openings:
            ogs = op.get("grid_span") or {}
            try:
                ox1, oy1 = int(ogs["x_start"]), int(ogs["y_start"])
                ox2, oy2 = int(ogs.get("x_end", ox1)), int(ogs.get("y_end", oy1))
            except (KeyError, TypeError, ValueError):
                continue
            for room in (a, b):
                gs = room.get("grid_span") or {}
                try:
                    rx1, ry1 = int(gs["x_start"]), int(gs["y_start"])
                    rx2, ry2 = int(gs.get("x_end", rx1)), int(gs.get("y_end", ry1))
                except (KeyError, TypeError, ValueError):
                    return False
                if rx1 > rx2: rx1, rx2 = rx2, rx1
                if ry1 > ry2: ry1, ry2 = ry2, ry1
                if not (rx1 - 1 <= ox1 <= rx2 + 1 and ry1 - 1 <= oy1 <= ry2 + 1):
                    break
            else:
                return True
        return False

    for room in rooms:
        existing = list(room.get("connects_to") or [])
        derived: List[str] = list(existing)
        for other in rooms:
            if other is room:
                continue
            other_id = other.get("id")
            if not other_id or other_id in derived:
                continue
            if _share_wall(room.get("grid_span") or {}, other.get("grid_span") or {}):
                derived.append(other_id)
        # Keep original ordering, dedupe
        seen = set()
        room["connects_to"] = [x for x in derived if not (x in seen or seen.add(x))]

    # Doors/openings: if connects_to is empty, find the two rooms they touch
    for op in openings:
        if op.get("connects_to"):
            continue
        gs = op.get("grid_span") or {}
        touching: List[str] = []
        for room in rooms:
            rgs = room.get("grid_span") or {}
            try:
                rx1, ry1 = int(rgs["x_start"]), int(rgs["y_start"])
                rx2, ry2 = int(rgs.get("x_end", rx1)), int(rgs.get("y_end", ry1))
                ox1, oy1 = int(gs["x_start"]), int(gs["y_start"])
                ox2, oy2 = int(gs.get("x_end", ox1)), int(gs.get("y_end", oy1))
            except (KeyError, TypeError, ValueError):
                continue
            if rx1 > rx2: rx1, rx2 = rx2, rx1
            if ry1 > ry2: ry1, ry2 = ry2, ry1
            if rx1 - 1 <= ox1 <= rx2 + 1 and ry1 - 1 <= oy1 <= ry2 + 1:
                touching.append(room.get("id"))
        if len(touching) >= 2:
            op["connects_to"] = touching[:2]

    plan["rooms_and_elements"] = cleaned
    return plan


def _plan_to_image_prompt(plan: Dict[str, Any], style: str, notes: str) -> str:
    """Turn layout JSON into a detailed blueprint image prompt for high-quality rendering."""
    grid = plan.get("grid_dimensions") or {}
    grid_w = int(grid.get("width") or 6)
    grid_h = int(grid.get("height") or 6)
    plot_area = plan.get("plot_area_sqft") or "—"
    cell_size = grid.get("cell_size_ft", "5")

    lines: List[str] = [
        f"Create a precise, professional 2D architectural floor plan blueprint.",
        f"",
        f"DRAWING SPECIFICATIONS:",
        f"  • Top-down orthographic view, single-story residential home",
        f"  • Total plot area: approximately {plot_area} sq ft",
        f"  • Grid-based layout: {grid_w} columns × {grid_h} rows, each cell ≈ {cell_size} ft",
        f"  • Style: clean black ink lines on pure white background",
        f"  • Exterior walls: THICK double-line (heavy weight)",
        f"  • Interior walls: thin single-line (light weight)",
        f"  • Cross-hatching on wall sections for structural emphasis",
        f"",
        f"ARCHITECTURAL SYMBOLS (must include):",
        f"  • Doors: quarter-circle arc showing swing direction",
        f"  • Windows: parallel lines with tick marks on exterior walls",
        f"  • Entry door: larger arc with 'ENTRY' label",
        f"  • Dimension lines with measurements in feet along exterior edges",
        f"",
        f"LABELING:",
        f"  • Each room: UPPERCASE name centered inside (e.g., MASTER BEDROOM, KITCHEN)",
        f"  • Area in sq ft below each room name (e.g., '150 sqft')",
        f"  • Font: clean sans-serif, legible at any zoom level",
    ]

    rooms = [el for el in plan.get("rooms_and_elements", []) if el.get("type") not in ELEMENT_TYPES]
    openings = [el for el in plan.get("rooms_and_elements", []) if el.get("type") in ELEMENT_TYPES]

    if rooms:
        lines.append("")
        lines.append("ROOM LAYOUT (follow this grid placement EXACTLY):")
        for el in rooms:
            gs = el.get("grid_span") or {}
            try:
                x1, y1 = int(gs.get("x_start", 1)), int(gs.get("y_start", 1))
                x2, y2 = int(gs.get("x_end", x1)), int(gs.get("y_end", y1))
            except (TypeError, ValueError):
                continue
            label = el.get("label") or el.get("id") or el.get("type")
            rtype = el.get("type", "")
            area = el.get("area_sqft")
            area_text = f" — {area} sqft" if area else ""
            w = x2 - x1 + 1
            h = y2 - y1 + 1

            # Add type-specific drawing hints
            hint = ""
            if rtype == "Master Bedroom":
                hint = " [large room, draw spaciously]"
            elif rtype == "Bathroom":
                hint = " [small room, show toilet & sink symbols]"
            elif rtype == "Kitchen":
                hint = " [show countertop L-shape along walls]"
            elif rtype == "Garage":
                hint = " [show car parking outline, wider door]"
            elif rtype == "Outdoor":
                hint = " [hatched or dotted boundary for outdoor area]"

            lines.append(f"  • {label} ({rtype}): columns {x1}–{x2}, rows {y1}–{y2} ({w}×{h} cells){area_text}{hint}")

    if openings:
        lines.append("")
        lines.append("DOORS & WINDOWS (draw symbols only, no extra labels):")
        for el in openings[:15]:
            gs = el.get("grid_span") or {}
            try:
                x1, y1 = int(gs.get("x_start", 1)), int(gs.get("y_start", 1))
            except (TypeError, ValueError):
                continue
            kind = el.get("type", "Door")
            label = el.get("label") or el.get("id") or kind
            wall = el.get("opening_wall") or ""
            connects = el.get("connects_to") or []
            conn_text = f" (between {' & '.join(connects[:2])})" if connects else ""
            lines.append(f"  • {kind} '{label}' at grid ({x1},{y1})" + (f" on {wall} wall" if wall else "") + conn_text)

    lines.extend([
        "",
        "FINISHING TOUCHES:",
        "  • North arrow (↑ N) in the top-right corner",
        "  • Plot boundary line (dashed) around the entire layout",
        f"  • Title block bottom-right: 'NAQSHA NAVEES' with plot dimensions '{plan.get('plot_area_sqft', '')} sqft'",
        "  • Grid lines: faint dotted lines showing the planning grid",
        "",
        "STRICT PROHIBITIONS:",
        "  • NO 3D rendering, NO perspective view, NO isometric",
        "  • NO furniture (except kitchen counter outline and bathroom fixture symbols)",
        "  • NO colors — pure black and white only",
        "  • NO photographs or photorealistic elements",
        "  • NO text outside of room labels and dimensions",
    ])

    if notes:
        lines.append(f"\nADDITIONAL NOTES: {notes}")

    return "\n".join(lines)


ROOM_TYPES_HABITABLE = {
    "Bedroom", "Master Bedroom", "Bathroom", "Kitchen",
    "Living Room", "Dining Room", "Circulation", "Storage",
    "Functional", "Garage",
}
ELEMENT_TYPES = {"Door", "Window", "Opening"}


def _cells_of(span: Dict[str, Any]) -> set:
    """Return the set of (x, y) integer cells covered by a grid_span. Doors,
    windows and openings often have zero-area spans on a wall — those return
    a single cell coord too."""
    try:
        x1, y1 = int(span.get("x_start")), int(span.get("y_start"))
        x2, y2 = int(span.get("x_end", x1)), int(span.get("y_end", y1))
    except (TypeError, ValueError):
        return set()
    if x2 < x1: x1, x2 = x2, x1
    if y2 < y1: y1, y2 = y2, y1
    return {(x, y) for x in range(x1, x2 + 1) for y in range(y1, y2 + 1)}


def _validate_plan(plan: Dict[str, Any], data: GeminiLayoutRequest) -> List[str]:
    """Return a list of human-readable validation errors. Empty list = clean."""
    errors: List[str] = []
    elements = plan.get("rooms_and_elements") or []
    if not elements:
        return ["Plan has no rooms_and_elements."]

    grid_w, grid_h = data.grid_width, data.grid_height
    grid_cells = grid_w * grid_h

    by_id: Dict[str, Dict[str, Any]] = {}
    rooms: List[Dict[str, Any]] = []
    for el in elements:
        if not isinstance(el, dict):
            continue
        eid = el.get("id")
        if not eid:
            continue
        by_id[eid] = el
        if el.get("type") in ROOM_TYPES_HABITABLE:
            rooms.append(el)

    # R1 — overlaps + grid bounds
    cell_owner: Dict[tuple, str] = {}
    used_cells = 0
    for room in rooms:
        cells = _cells_of(room.get("grid_span") or {})
        if not cells:
            errors.append(f"Room '{room.get('id')}' has invalid grid_span.")
            continue
        for c in cells:
            if not (1 <= c[0] <= grid_w and 1 <= c[1] <= grid_h):
                errors.append(
                    f"Room '{room.get('id')}' cell {c} is outside the {grid_w}×{grid_h} grid."
                )
            elif c in cell_owner:
                errors.append(
                    f"Overlap: cell {c} is claimed by both '{cell_owner[c]}' and '{room.get('id')}'."
                )
            else:
                cell_owner[c] = room.get("id")
                used_cells += 1

    # Area budget
    coverage = used_cells / grid_cells if grid_cells else 0
    if coverage < 0.65:
        errors.append(
            f"Area coverage is only {coverage:.0%} of the grid — use more of the plot."
        )

    # Room size and aspect ratio validation
    MIN_SIZES = {
        "Master Bedroom": (2, 2),
        "Bedroom": (2, 2),
        "Living Room": (2, 2),
        "Kitchen": (2, 2),
        "Dining Room": (2, 2),
        "Garage": (2, 2),
        "Bathroom": (1, 2),
        "Storage": (1, 2),
    }
    for room in rooms:
        rtype = room.get("type", "")
        gs = room.get("grid_span") or {}
        try:
            x1, y1 = int(gs["x_start"]), int(gs["y_start"])
            x2, y2 = int(gs["x_end"]), int(gs["y_end"])
        except (KeyError, TypeError, ValueError):
            continue
        w = abs(x2 - x1) + 1
        h = abs(y2 - y1) + 1
        min_dims = MIN_SIZES.get(rtype)
        if min_dims:
            min_w, min_h = min_dims
            if (w < min_w and h < min_h) or (min(w, h) < min(min_w, min_h)):
                errors.append(
                    f"Room '{room.get('id')}' ({rtype}) is {w}×{h} — minimum is {min_w}×{min_h}."
                )
        # Aspect ratio check for habitable rooms
        if rtype in ("Master Bedroom", "Bedroom", "Living Room", "Kitchen", "Dining Room"):
            aspect = max(w, h) / max(min(w, h), 1)
            if aspect > 2.5:
                errors.append(
                    f"Room '{room.get('id')}' ({rtype}) has aspect ratio {aspect:.1f}:1 — max allowed is 2:1."
                )

    # Ensuite isolation check — ensuite should ONLY connect to its master bedroom
    ensuites = [r for r in rooms if r.get("type") == "Bathroom" and
                ("ensuite" in (r.get("id") or "").lower() or "ens" in (r.get("label") or "").lower())]
    for ens in ensuites:
        connects = ens.get("connects_to") or []
        non_master = [c for c in connects if "master" not in c.lower() and "mbr" not in c.lower()
                      and c != ens.get("id")]
        if non_master:
            errors.append(
                f"Ensuite '{ens.get('id')}' connects to non-master rooms: {non_master}. "
                f"Ensuites should ONLY connect to their own Master Bedroom."
            )

    # R3 — master ensuite check
    masters = [r for r in rooms if r.get("type") == "Master Bedroom"]
    master_baths = [
        r for r in rooms if r.get("type") == "Bathroom" and (
            (r.get("label") or "").upper().find("MASTER") >= 0 or
            "master" in (r.get("id") or "").lower() or
            "ensuite" in (r.get("id") or "").lower()
        )
    ]
    if data.master_suites > 0:
        if len(masters) < data.master_suites:
            errors.append(
                f"{data.master_suites} master suite(s) requested but only {len(masters)} Master Bedroom(s) found."
            )
        if len(master_baths) < data.master_suites:
            errors.append(
                f"Each Master Bedroom must have an ENSUITE Master Bathroom (id contains 'master' or label contains 'MASTER')."
            )
    # R2 — reachability from main entry / foyer / living
    entry_seeds = []
    for el in elements:
        if el.get("type") == "Door" and "entry" in (el.get("id") or "").lower():
            entry_seeds.extend(el.get("connects_to") or [])
        if el.get("type") == "Circulation" and (
            "foyer" in (el.get("id") or "").lower() or
            "foyer" in (el.get("label") or "").lower()
        ):
            entry_seeds.append(el.get("id"))
    # Fallback: any Living Room as the seed
    if not entry_seeds:
        for r in rooms:
            if r.get("type") == "Living Room":
                entry_seeds.append(r.get("id"))
                break

    if entry_seeds:
        adjacency: Dict[str, set] = {r.get("id"): set(r.get("connects_to") or []) for r in rooms}
        # Make adjacency symmetric — a connection should imply both directions
        for rid, neighbours in list(adjacency.items()):
            for n in neighbours:
                adjacency.setdefault(n, set()).add(rid)
        seen = set()
        stack = [s for s in entry_seeds if s in adjacency]
        while stack:
            cur = stack.pop()
            if cur in seen:
                continue
            seen.add(cur)
            stack.extend(adjacency.get(cur, set()) - seen)
        unreached = [
            r.get("id") for r in rooms
            if r.get("id") not in seen and r.get("type") not in ("Storage", "Outdoor")
        ]
        if unreached:
            errors.append(
                f"Deadlock: these rooms aren't reachable from the entry/foyer/living via connects_to: "
                f"{', '.join(unreached[:6])}{'…' if len(unreached) > 6 else ''}."
            )
    else:
        errors.append("Cannot determine entry/foyer/living seed for reachability check — add a Foyer or main entry Door.")

    # R6 / R8 — main entry door must exist
    if not any(
        el.get("type") == "Door" and "entry" in (el.get("id") or "").lower()
        for el in elements
    ):
        errors.append("No main entry Door (id should contain 'entry').")

    return errors


def _validate_bathroom_adjacency(plan: Dict[str, Any]) -> List[str]:
    """Check that no two bathrooms share a wall."""
    errors: List[str] = []
    elements = plan.get("rooms_and_elements") or []
    bathrooms = [e for e in elements if e.get("type") == "Bathroom"]
    for i, a in enumerate(bathrooms):
        for b in bathrooms[i + 1:]:
            if _share_wall(a.get("grid_span") or {}, b.get("grid_span") or {}):
                errors.append(
                    f"Bathrooms '{a.get('id')}' and '{b.get('id')}' share a wall — "
                    f"separate them with another room between."
                )
    return errors


def _generate_plan_json(client, data: GeminiLayoutRequest) -> Dict[str, Any]:
    """Stage 1 — Use Gemini AI for intelligent layout, fall back to deterministic."""
    from google.genai import types  # type: ignore

    data = _effective_request(data)
    gw, gh = data.grid_width, data.grid_height
    prompt = _build_requirements_prompt(data)
    schema = _floor_plan_schema(gw, gh)

    plan = None
    gemini_ok = False

    # --- Try Gemini AI first for intelligent layout ---
    try:
        response = _wrap_gemini_call(
            lambda: client.models.generate_content(
                model=settings.GEMINI_PLAN_MODEL,
                contents=[prompt],
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=schema,
                    temperature=0.4,
                ),
            ),
            stage="plan",
            model=settings.GEMINI_PLAN_MODEL,
        )

        raw_text = ""
        for cand in (response.candidates or []):
            for part in (cand.content.parts or []):
                if hasattr(part, "text") and part.text:
                    raw_text += part.text

        if raw_text.strip():
            plan = json.loads(raw_text)
            gemini_ok = True
    except HTTPException:
        # Quota / permission errors — fall back to deterministic
        plan = None
    except Exception:
        plan = None

    # --- Fall back to deterministic if Gemini failed ---
    if not plan or not plan.get("rooms_and_elements"):
        plan = _build_deterministic_plan(data)
        gemini_ok = False

    plan = _normalize_plan(plan, data)
    plan["layout_source"] = "gemini" if gemini_ok else "deterministic"

    issues = _validate_plan(plan, data)
    bath_issues = _validate_bathroom_adjacency(plan)
    issues.extend(bath_issues)

    if issues:
        # Second pass: force overlap repair
        rooms = [
            el for el in plan.get("rooms_and_elements") or []
            if el.get("type") not in ELEMENT_TYPES
        ]
        if rooms:
            _resolve_overlaps(rooms, data.grid_width, data.grid_height)
        plan = _normalize_plan(plan, data)
        issues = _validate_plan(plan, data)
        bath_issues = _validate_bathroom_adjacency(plan)
        issues.extend(bath_issues)
    if issues:
        plan["validation_warnings"] = issues
    plan["grid_used"] = {"width": data.grid_width, "height": data.grid_height}
    return plan


def _render_image(client, plan: Dict[str, Any], style: str, notes: str, user_id: int) -> tuple[str, float]:
    """Stage 2 — JSON layout → blueprint PNG. Returns (filename, seconds)."""
    from google.genai import types  # type: ignore

    started = time.perf_counter()
    prompt = _plan_to_image_prompt(plan, style=style, notes=notes)

    response = _wrap_gemini_call(
        lambda: client.models.generate_content(
            model=settings.GEMINI_IMAGE_MODEL,
            contents=[prompt],
            config=types.GenerateContentConfig(
                response_modalities=["IMAGE", "TEXT"],
            ),
        ),
        stage="image",
        model=settings.GEMINI_IMAGE_MODEL,
    )

    image_bytes: Optional[bytes] = None
    for cand in (response.candidates or []):
        for part in (cand.content.parts or []):
            inline = getattr(part, "inline_data", None)
            if inline and getattr(inline, "data", None):
                image_bytes = inline.data
                break
        if image_bytes:
            break

    if not image_bytes:
        raise HTTPException(
            status_code=502,
            detail="Nano Banana Pro returned no image data. Try again or check your Gemini quota.",
        )

    # Persist as PNG (Nano Banana Pro returns PNG bytes by default).
    filename = f"user{user_id}_gemini_{uuid.uuid4().hex}.png"
    user_bucket = BUCKET_DIR / f"user_{user_id}"
    user_bucket.mkdir(parents=True, exist_ok=True)
    bucket_path = user_bucket / filename
    bucket_path.write_bytes(image_bytes)
    shutil.copy(bucket_path, OUTPUT_DIR / filename)

    elapsed = round(time.perf_counter() - started, 3)
    return filename, elapsed


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.post("/preview-prompt")
def preview_prompt(data: GeminiLayoutRequest, current_user: dict = Depends(get_current_user)):
    _ = current_user
    resolved = _effective_request(data)
    return {
        "status": "success",
        "prompt": _build_requirements_prompt(resolved),
        "grid_width": resolved.grid_width,
        "grid_height": resolved.grid_height,
        "use_grid": data.use_grid,
    }


@router.post("/generate-json")
def generate_json(data: JsonOnlyRequest, current_user: dict = Depends(get_current_user)):
    _ = current_user
    client = _require_client()
    started = time.perf_counter()
    plan = _generate_plan_json(client, _effective_request(data))
    return {
        "status": "success",
        "plan": plan,
        "plan_seconds": round(time.perf_counter() - started, 3),
        "model": settings.GEMINI_PLAN_MODEL,
    }


@router.post("/generate-image")
def generate_image(
    data: ImageOnlyRequest,
    current_user: dict = Depends(get_current_user),
):
    if not data.plan_json or not data.plan_json.get("rooms_and_elements"):
        raise HTTPException(status_code=400, detail="plan_json is empty or malformed.")

    client = _require_client()
    user_id = int(current_user.get("id"))
    filename, elapsed = _render_image(client, data.plan_json, data.style, data.notes, user_id)
    return {
        "status": "success",
        "image_filename": filename,
        "image_url": f"/api/engine-gemini/generated/{filename}",
        "image_seconds": elapsed,
        "model": settings.GEMINI_IMAGE_MODEL,
    }


@router.post("/generate-full")
def generate_full(
    data: GeminiLayoutRequest,
    current_user: dict = Depends(get_current_user),
):
    """One-shot: form → JSON → image. Useful for the Studio UI."""
    client = _require_client()
    user_id = int(current_user.get("id"))
    data = _effective_request(data)

    plan_started = time.perf_counter()
    plan = _generate_plan_json(client, data)
    plan_seconds = round(time.perf_counter() - plan_started, 3)

    filename, image_seconds = _render_image(client, plan, data.style, data.notes, user_id)

    return {
        "status": "success",
        "plan": plan,
        "image_filename": filename,
        "image_url": f"/api/engine-gemini/generated/{filename}",
        "plan_seconds": plan_seconds,
        "image_seconds": image_seconds,
        "total_seconds": round(plan_seconds + image_seconds, 3),
        "plan_model": settings.GEMINI_PLAN_MODEL,
        "image_model": settings.GEMINI_IMAGE_MODEL,
    }


@router.post("/save-layout")
def save_layout(
    data: SaveGeminiLayoutRequest,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    user_id = int(current_user.get("id"))
    bucket_path = BUCKET_DIR / f"user_{user_id}" / data.image_filename
    if not bucket_path.exists():
        raise HTTPException(status_code=404, detail="Image not found.")

    try:
        plot = PlotInput(
            user_id=user_id,
            plot_width=data.plot_width,
            plot_length=data.plot_length,
            area=round(data.plot_width * data.plot_length, 2),
        )
        db.add(plot)
        db.flush()

        room_req = RoomRequirement(
            plot_id=plot.id,
            master_suites=data.master_suites,
            bedrooms=data.bedrooms,
            bathrooms=data.bathrooms,
            kitchen=data.kitchens,
            living_room=data.living_areas,
            dining_room=data.dining_rooms,
            garage=1 if data.garage else 0,
            lawn=1 if data.lawn else 0,
            store_room=data.store_rooms,
            study_room=1 if data.prayer_room else 0,
            guest_room=1 if data.servant_quarter else 0,
        )
        db.add(room_req)

        layout = GeneratedLayout(
            user_id=user_id,
            plot_id=plot.id,
            layout_image=f"/api/engine-gemini/generated/{data.image_filename}",
            generation_time=data.generation_time,
            status=data.status,
        )
        db.add(layout)
        db.commit()
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail=str(exc))

    return {"status": "success", "message": "Saved"}


@router.get("/generated/{filename}")
def serve_generated_image(filename: str):
    file_path = OUTPUT_DIR / filename
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(file_path)


@router.get("/health")
def gemini_health():
    """Cheap status probe — does the server have a key configured?"""
    return {
        "configured": bool((settings.GEMINI_API_KEY or "").strip()),
        "plan_model": settings.GEMINI_PLAN_MODEL,
        "image_model": settings.GEMINI_IMAGE_MODEL,
    }
