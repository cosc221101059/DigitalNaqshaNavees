import os
import shutil
import sys
import uuid
import time
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from gradio_client import Client
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.core.config import settings
from app.core.security import get_current_user
from app.models.engine import PlotInput, RoomRequirement, GeneratedLayout

router = APIRouter(prefix="/api/engine", tags=["engine"])

OUTPUT_DIR = Path(__file__).resolve().parents[2] / "generated"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
BUCKET_DIR = Path(__file__).resolve().parents[2] / "bucket" / "generated_layouts"
BUCKET_DIR.mkdir(parents=True, exist_ok=True)

class LayoutRequest(BaseModel):
    plot_width: float = Field(default=30, gt=0)
    plot_length: float = Field(default=60, gt=0)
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
    store_room: bool = False
    prayer_room: bool = False
    servant_quarter: bool = False
    terrace: bool = False
    front_yard: bool = False
    style: str = "modern"
    notes: str = ""
    size: int = Field(default=768, ge=512, le=1024)
    seed: int = 0
    steps: int = Field(default=28, ge=5, le=60)
    guidance: float = Field(default=4.5, ge=1.0, le=20.0)
    final_prompt: str = ""

class SaveLayoutRequest(LayoutRequest):
    image_filename: str
    generation_time: float = Field(default=0.0, ge=0.0)
    status: str = "generated"

def _expand_labels(base_name: str, count: int):
    if count <= 0:
        return []
    if count == 1:
        return [base_name]
    return [f"{base_name} {idx}" for idx in range(1, count + 1)]

def generate_master_prompt(data: LayoutRequest) -> str:
    style = data.style.strip().lower() or "modern"
    labels = []
    labels.extend(_expand_labels("Master Suite", data.master_suites))
    labels.extend(_expand_labels("Bedroom", data.bedrooms))
    labels.extend(_expand_labels("Bathroom", data.bathrooms))
    labels.extend(_expand_labels("Living Area", data.living_areas))
    labels.extend(_expand_labels("Kitchen", data.kitchens))
    labels.extend(_expand_labels("Dining Room", data.dining_rooms))
    labels.extend(_expand_labels("Store Room", data.store_rooms))

    if data.garage:
        labels.append("Garage")
    if data.lawn:
        labels.append("Front Lawn")
    if data.prayer_room:
        labels.append("Prayer Room")
    if data.servant_quarter:
        labels.append("Servant Quarter")

    if labels:
        if len(labels) == 1:
            labels_text = f'"{labels[0]}"'
        elif len(labels) == 2:
            labels_text = f'"{labels[0]}", and "{labels[1]}"'
        else:
            labels_text = ", ".join([f'"{label}"' for label in labels[:-1]]) + f', and "{labels[-1]}"'
    else:
        labels_text = '"Living Area"'

    return (
        f"Professional 2D architectural floor plan, {data.plot_width}x{data.plot_length} foot plot, "
        f"{data.floors}-storey {style} house. "
        "Top-down orthographic projection, black vector lines on white background. "
        f"Layout includes exactly: {labels_text}. "
        "Technical blueprint style: hatched walls, door-swing arcs, window symbols, and dimension lines. "
        "Clean uppercase labels in quotes, north arrow included. "
        "High-contrast, minimalist, no 3D elements."
    )

def generate_negative_prompt(data: LayoutRequest) -> str:
    negatives = [
        "3D rendering", "perspective", "isometric", "shaded", "color", 
        "furniture", "textures", "low-res", "blurry", "walls with shadows",
        "human figures", "landscape photography", "photorealistic",
        "labels with counts", "(s) in labels", "labels starting with 0", "gibberish text"
    ]

    return ", ".join(negatives)


@router.post("/preview-prompt")
def preview_prompt(
    data: LayoutRequest,
    current_user: dict = Depends(get_current_user),
):
    _ = current_user
    prompt = generate_master_prompt(data)
    return {"status": "success", "prompt": prompt}

@router.post("/generate-layout")
def generate_layout(
    data: LayoutRequest,
    current_user: dict = Depends(get_current_user),
):
    hf_token = settings.HF_TOKEN.strip()
    if not hf_token:
        raise HTTPException(status_code=400, detail="HF_TOKEN missing.")

    prompt = data.final_prompt.strip() if data.final_prompt.strip() else generate_master_prompt(data)
    negative_prompt = generate_negative_prompt(data)
    user_id = int(current_user.get("id"))
    generation_started = time.perf_counter()

    try:
        os.environ["HF_HUB_DISABLE_PROGRESS_BARS"] = "1"
        # gradio_client renamed `hf_token` -> `token` in newer versions; try both.
        try:
            client = Client("black-forest-labs/FLUX.2-dev", token=hf_token, verbose=False)
        except TypeError:
            client = Client("black-forest-labs/FLUX.2-dev", hf_token=hf_token, verbose=False)

        base_kwargs = dict(
            prompt=prompt,
            seed=data.seed,
            randomize_seed=True,
            width=data.size,
            height=data.size,
            num_inference_steps=data.steps,
            guidance_scale=data.guidance,
            api_name="/infer",
        )
        try:
            result = client.predict(**base_kwargs, negative_prompt=negative_prompt)
        except TypeError:
            # Some FLUX app versions do not expose negative_prompt.
            result = client.predict(**base_kwargs)

        image_temp_path, used_seed = result
        filename = f"user{user_id}_{uuid.uuid4().hex}.webp"
        user_bucket_dir = BUCKET_DIR / f"user_{user_id}"
        user_bucket_dir.mkdir(parents=True, exist_ok=True)
        
        local_bucket_path = user_bucket_dir / filename
        shutil.copy(image_temp_path, local_bucket_path)
        shutil.copy(local_bucket_path, OUTPUT_DIR / filename)
        
        return {
            "status": "success",
            "image_filename": filename,
            "image_url": f"/api/engine/generated/{filename}",
            "generation_time": round(time.perf_counter() - generation_started, 3),
            "seed": str(used_seed),
            "prompt_used": prompt,
        }

    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Generation failed: {str(exc)}")

@router.post("/save-layout")
def save_layout(
    data: SaveLayoutRequest,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    user_id = int(current_user.get("id"))
    local_bucket_path = BUCKET_DIR / f"user_{user_id}" / data.image_filename
    
    if not local_bucket_path.exists():
        raise HTTPException(status_code=404, detail="Image not found.")

    try:
        plot_input = PlotInput(
            user_id=user_id,
            plot_width=data.plot_width,
            plot_length=data.plot_length,
            area=round(data.plot_width * data.plot_length, 2),
        )
        db.add(plot_input)
        db.flush()

        room_req = RoomRequirement(
            plot_id=plot_input.id,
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
            plot_id=plot_input.id,
            layout_image=f"/api/engine/generated/{data.image_filename}",
            generation_time=data.generation_time,
            status=data.status,
        )
        db.add(layout)
        db.commit()
        
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail=str(exc))

    return {"status": "success", "message": "Saved"}

@router.get("/my-layouts")
def get_user_layouts(current_user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    user_id = int(current_user.get("id"))
    rows = (
        db.query(GeneratedLayout, PlotInput, RoomRequirement)
        .select_from(GeneratedLayout)
        .join(PlotInput, GeneratedLayout.plot_id == PlotInput.id)
        .outerjoin(RoomRequirement, RoomRequirement.plot_id == PlotInput.id)
        .filter(GeneratedLayout.user_id == user_id)
        .order_by(GeneratedLayout.created_at.desc())
        .all()
    )
    
    result = []
    for layout, plot, room in rows:
        result.append({
            "generated_layout_id": layout.id,
            "image_url": layout.layout_image,
            "generation_time": layout.generation_time,
            "status": layout.status,
            "created_at": layout.created_at.isoformat() if layout.created_at else None,
            "plot_input": {
                "id": plot.id if plot else None,
                "plot_width": float(plot.plot_width) if plot and plot.plot_width is not None else 0.0,
                "plot_length": float(plot.plot_length) if plot and plot.plot_length is not None else 0.0,
                "area": float(plot.area) if plot and plot.area is not None else 0.0,
            },
            "room_requirement": {
                "master_suites": room.master_suites if room else 0,
                "bedrooms": room.bedrooms if room else 0,
                "bathrooms": room.bathrooms if room else 0,
                "kitchen": room.kitchen if room else 0,
                "living_room": room.living_room if room else 0,
                "dining_room": room.dining_room if room else 0,
                "garage": room.garage if room else 0,
                "lawn": room.lawn if room else 0,
                "store_room": room.store_room if room else 0,
                "study_room": room.study_room if room else 0,
                "guest_room": room.guest_room if room else 0,
            }
        })
    return {"data": result}

@router.get("/generated/{filename}")
def serve_generated_image(filename: str):
    file_path = OUTPUT_DIR / filename
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(file_path)