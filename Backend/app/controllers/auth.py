from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from app.database import get_db
from app import models, schemas
from app.core import security
from pydantic import BaseModel

router = APIRouter(prefix="/api/auth", tags=["authentication"])

class LoginRequest(BaseModel):
    email: str
    password: str

@router.post("/register", response_model=schemas.user.UserResponse)
def register(user: schemas.user.UserCreate, db: Session = Depends(get_db)):
    if db.query(models.user.User).filter(models.user.User.email == user.email).first():
        raise HTTPException(status_code=400, detail="Email already registered")
    if db.query(models.admin.Admin).filter(models.admin.Admin.email == user.email).first():
        raise HTTPException(status_code=400, detail="Email already registered")
    
    hashed_password = security.get_password_hash(user.password)
    db_user = models.user.User(
        name=user.name,
        email=user.email,
        phone=user.phone,
        password=hashed_password,
        role="user"
    )
    db.add(db_user)
    db.commit()
    db.refresh(db_user)
    return db_user

@router.post("/login")
def login(credentials: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(models.user.User).filter(models.user.User.email == credentials.email).first()
    admin = db.query(models.admin.Admin).filter(models.admin.Admin.email == credentials.email).first()

    account = admin if admin else user
    if not account:
        raise HTTPException(status_code=401, detail="Incorrect email or password")
    
    if not security.verify_password(credentials.password, account.password):
        raise HTTPException(status_code=401, detail="Incorrect email or password")

    default_role = "admin" if admin else "user"
    role = security._normalize_role(getattr(account, "role", None), default=default_role)
    access_token = security.create_access_token(
        data={"sub": account.email, "id": account.id, "role": role}
    )
    return {"access_token": access_token, "token_type": "bearer", "role": role}
