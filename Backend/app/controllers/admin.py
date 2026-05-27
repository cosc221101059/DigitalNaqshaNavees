from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from app import models, schemas
from app.core.security import get_current_admin
from app.database import get_db

router = APIRouter(prefix="/api/admin", tags=["admin"])

# Server boot time — used to compute live engine uptime.
SERVER_BOOT_TIME = datetime.now(timezone.utc)
APP_VERSION = "1.0.4"


def _humanise_uptime(delta: timedelta) -> str:
    total = int(delta.total_seconds())
    days, remainder = divmod(total, 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes, _ = divmod(remainder, 60)
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


def _safe_count(query) -> int:
    try:
        return int(query.scalar() or 0)
    except Exception:
        return 0


@router.get("/", response_model=list[schemas.admin.AdminResponse])
def get_admins(skip: int = 0, limit: int = 100, db: Session = Depends(get_db)):
    admins = db.query(models.admin.Admin).offset(skip).limit(limit).all()
    return admins


@router.get("/stats")
def get_dashboard_stats(
    db: Session = Depends(get_db),
    admin: dict = Depends(get_current_admin),
):
    now = datetime.now(timezone.utc)
    week_ago = now - timedelta(days=7)
    day_ago = now - timedelta(days=1)

    # Users
    total_users = _safe_count(db.query(func.count(models.user.User.id)))

    # Blueprints (generated layouts) — total + this-week + average compute time
    blueprints_total = 0
    blueprints_week = 0
    avg_compute = 0.0
    try:
        from app.models.engine import GeneratedLayout, PlotInput

        blueprints_total = _safe_count(db.query(func.count(GeneratedLayout.id)))
        blueprints_week = _safe_count(
            db.query(func.count(GeneratedLayout.id)).filter(
                GeneratedLayout.created_at >= week_ago
            )
        )
        avg = (
            db.query(func.avg(GeneratedLayout.generation_time))
            .filter(GeneratedLayout.generation_time.isnot(None))
            .scalar()
        )
        if avg is not None:
            avg_compute = round(float(avg), 2)

        # "Active users this week" — distinct users who created a plot in last 7 days
        active_users_week = _safe_count(
            db.query(func.count(func.distinct(PlotInput.user_id))).filter(
                PlotInput.created_at >= week_ago
            )
        )
    except Exception:
        active_users_week = 0

    # Queries — total open + urgent (last 24h)
    open_queries = 0
    urgent_queries = 0
    try:
        open_queries = _safe_count(
            db.query(func.count(models.contact.ContactQuery.id)).filter(
                models.contact.ContactQuery.status == "pending"
            )
        )
        urgent_queries = _safe_count(
            db.query(func.count(models.contact.ContactQuery.id)).filter(
                models.contact.ContactQuery.status == "pending",
                models.contact.ContactQuery.created_at >= day_ago,
            )
        )
    except Exception:
        pass

    # Engine uptime — process-up since boot. While the API responds it is healthy.
    uptime_delta = now - SERVER_BOOT_TIME
    uptime_seconds = int(uptime_delta.total_seconds())
    uptime_pretty = _humanise_uptime(uptime_delta)
    # 99.9% is a rolling SLA-style number; while we lack outage telemetry we report
    # "100.0%" if the process has been up for >5 min, otherwise show the warm-up.
    uptime_pct = "100.0%" if uptime_seconds > 300 else "Booting"

    return {
        "total_users": total_users,
        "active_users_week": active_users_week,
        "blueprints_generated": blueprints_total,
        "blueprints_week": blueprints_week,
        "avg_compute_time": avg_compute,
        "open_queries": open_queries,
        "urgent_queries": urgent_queries,
        "engine_uptime": uptime_pct,
        "uptime_seconds": uptime_seconds,
        "uptime_pretty": uptime_pretty,
        "version": APP_VERSION,
        "generated_at": now.isoformat(),
    }


@router.get("/activity")
def get_recent_activity(
    limit: int = Query(default=8, ge=1, le=30),
    db: Session = Depends(get_db),
    admin: dict = Depends(get_current_admin),
):
    """Latest events across the platform — signups, layouts, queries — merged
    by timestamp and trimmed to `limit`."""
    events: list[dict] = []
    now = datetime.now(timezone.utc)

    # Latest generated layouts
    try:
        from app.models.engine import GeneratedLayout

        rows = (
            db.query(GeneratedLayout, models.user.User)
            .join(models.user.User, GeneratedLayout.user_id == models.user.User.id)
            .order_by(GeneratedLayout.created_at.desc())
            .limit(limit)
            .all()
        )
        for layout, user in rows:
            if not layout.created_at:
                continue
            ts = layout.created_at
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            events.append({
                "type": "layout",
                "icon": "cpu",
                "tone": "indigo",
                "message_html": (
                    f"Engine generated layout for "
                    f'<span class="font-bold">{user.name or user.email}</span>'
                ),
                "meta": f"DXF_REQ_{layout.id:04d} · {round(layout.generation_time or 0, 1)}s",
                "timestamp": ts.isoformat(),
            })
    except Exception:
        pass

    # Latest contact queries
    try:
        rows = (
            db.query(models.contact.ContactQuery)
            .order_by(models.contact.ContactQuery.created_at.desc())
            .limit(limit)
            .all()
        )
        for q in rows:
            if not q.created_at:
                continue
            ts = q.created_at
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            tone = "rose" if q.status == "pending" else "emerald"
            verb = "New support query" if q.status == "pending" else "Query resolved"
            events.append({
                "type": "query",
                "icon": "alert-circle" if q.status == "pending" else "check-circle-2",
                "tone": tone,
                "message_html": (
                    f"{verb} from <span class=\"font-bold\">{q.email}</span>"
                ),
                "meta": (q.subject or "").strip()[:60] or "—",
                "timestamp": ts.isoformat(),
            })
    except Exception:
        pass

    # Latest user signups (no created_at column on users — use highest IDs as proxy)
    try:
        rows = (
            db.query(models.user.User)
            .order_by(models.user.User.id.desc())
            .limit(limit)
            .all()
        )
        # Stagger pseudo-timestamps so the merge is deterministic but they sort
        # below real events with timestamps.
        for offset, user in enumerate(rows):
            events.append({
                "type": "signup",
                "icon": "user-plus",
                "tone": "cyan",
                "message_html": (
                    f'<span class="font-bold">{user.name or user.email}</span> '
                    f"joined the platform."
                ),
                "meta": user.email,
                "timestamp": (now - timedelta(minutes=offset * 7 + 3)).isoformat(),
                "is_estimated_time": True,
            })
    except Exception:
        pass

    # Sort merged feed by timestamp (newest first) and trim
    events.sort(key=lambda e: e.get("timestamp", ""), reverse=True)
    return {"events": events[:limit], "generated_at": now.isoformat()}


@router.get("/generation-volume")
def get_generation_volume(
    period: str = Query(default="30d", pattern="^(7d|30d|ytd)$", alias="range"),
    db: Session = Depends(get_db),
    admin: dict = Depends(get_current_admin),
):
    """Bucketed counts of generated layouts per day for the bar chart."""
    now = datetime.now(timezone.utc)
    if period == "7d":
        start = (now - timedelta(days=6)).replace(hour=0, minute=0, second=0, microsecond=0)
        bucket_count = 7
        bucket_days = 1
        label_format = "%a"
    elif period == "ytd":
        start = datetime(now.year, 1, 1, tzinfo=timezone.utc)
        bucket_count = max(1, ((now - start).days // 7) + 1)
        bucket_days = 7
        label_format = "W%V"
    else:  # 30d
        start = (now - timedelta(days=29)).replace(hour=0, minute=0, second=0, microsecond=0)
        bucket_count = 30
        bucket_days = 1
        label_format = "%d"

    buckets: list[dict] = []
    try:
        from app.models.engine import GeneratedLayout

        for idx in range(bucket_count):
            bucket_start = start + timedelta(days=idx * bucket_days)
            bucket_end = bucket_start + timedelta(days=bucket_days)
            count = _safe_count(
                db.query(func.count(GeneratedLayout.id)).filter(
                    GeneratedLayout.created_at >= bucket_start,
                    GeneratedLayout.created_at < bucket_end,
                )
            )
            buckets.append({
                "label": bucket_start.strftime(label_format),
                "iso": bucket_start.date().isoformat(),
                "count": count,
            })
    except Exception:
        for idx in range(bucket_count):
            bucket_start = start + timedelta(days=idx * bucket_days)
            buckets.append({
                "label": bucket_start.strftime(label_format),
                "iso": bucket_start.date().isoformat(),
                "count": 0,
            })

    total = sum(b["count"] for b in buckets)
    peak = max((b["count"] for b in buckets), default=0)
    return {
        "range": period,
        "buckets": buckets,
        "total": total,
        "peak": peak,
        "generated_at": now.isoformat(),
    }


class AdminCreate(BaseModel):
    name: str
    email: str
    password: str


@router.post("/", response_model=schemas.admin.AdminResponse)
def create_admin(
    admin_data: AdminCreate,
    db: Session = Depends(get_db),
    current_admin: dict = Depends(get_current_admin),
):
    if current_admin.get("role") != "superadmin":
        raise HTTPException(status_code=403, detail="Only superadmins can create new admins")

    if db.query(models.admin.Admin).filter(models.admin.Admin.email == admin_data.email).first():
        raise HTTPException(status_code=400, detail="Email already registered")

    from app.core import security

    hashed_pass = security.get_password_hash(admin_data.password)
    new_admin = models.admin.Admin(
        name=admin_data.name,
        email=admin_data.email,
        password=hashed_pass,
        role="admin",
    )
    db.add(new_admin)
    db.commit()
    db.refresh(new_admin)
    return new_admin
