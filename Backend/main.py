from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.responses import RedirectResponse
import os
from app.database import engine, Base, SessionLocal
from app.core.security import get_password_hash

# Import your models here so SQLAlchemy knows about them before creating tables
from app.models import user, admin, contact, engine as app_engine
from app.controllers import admin as admin_controller, user as user_controller, auth, contact as contact_controller, engine as engine_controller, engine_gemini as engine_gemini_controller

# Optional: Ensure tables are created if they don't already exist
Base.metadata.create_all(bind=engine)

app = FastAPI(title="Digital Naqsha Navees API")

# Include Routers
app.include_router(admin_controller.router)
app.include_router(user_controller.router)
app.include_router(auth.router)
app.include_router(contact_controller.router)
app.include_router(engine_controller.router)
app.include_router(engine_gemini_controller.router)

@app.on_event("startup")
def startup_event():
    db = SessionLocal()
    try:
        if not db.query(admin.Admin).first():
            hashed_pw = get_password_hash("admin123")
            default_admin = admin.Admin(name="Super Admin", email="admin@digitalnaqsha.com", password=hashed_pw, role="superadmin")
            db.add(default_admin)
            db.commit()
        # Backfill empty roles so older accounts can log in and call APIs.
        from app.models.user import User
        dirty = False
        for row in db.query(User).filter((User.role == None) | (User.role == "")).all():  # noqa: E711
            row.role = "user"
            dirty = True
        for row in db.query(admin.Admin).filter((admin.Admin.role == None) | (admin.Admin.role == "")).all():  # noqa: E711
            row.role = "admin"
            dirty = True
        if dirty:
            db.commit()
    finally:
        db.close()

# Calculate paths for Frontend serving
current_dir = os.path.dirname(os.path.abspath(__file__))
frontend_dir = os.path.join(current_dir, "..", "Frontend")

# Root path redirecting to user/index.html
@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse(url="/user/index.html")

# Mount the entire Frontend directory at the root URL
# E.g. accessing /user/index.html will hit Frontend/user/index.html
app.mount("/", StaticFiles(directory=frontend_dir, html=True), name="frontend")
