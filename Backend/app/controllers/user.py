from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from app.database import get_db
from app import models, schemas
from pydantic import BaseModel
from app.core.security import get_current_admin, get_current_user

router = APIRouter(prefix="/api/users", tags=["users"])

@router.get("/", response_model=list[schemas.user.UserResponse])
def get_users(skip: int = 0, limit: int = 100, db: Session = Depends(get_db), admin: dict = Depends(get_current_admin)):
    users = db.query(models.user.User).offset(skip).limit(limit).all()
    return users

@router.delete("/{user_id}", status_code=204)
def delete_user(user_id: int, db: Session = Depends(get_db), admin: dict = Depends(get_current_admin)):
    db_user = db.query(models.user.User).filter(models.user.User.id == user_id).first()
    if not db_user:
        raise HTTPException(status_code=404, detail="User not found")
    
    db.delete(db_user)
    db.commit()
    return None

class UserUpdate(BaseModel):
    name: str | None = None
    password: str | None = None

@router.patch("/me", response_model=schemas.user.UserResponse)
def update_user_profile(update_data: UserUpdate, db: Session = Depends(get_db), current_user: dict = Depends(get_current_user)):
    db_user = db.query(models.user.User).filter(models.user.User.id == current_user.get("id")).first()
    if not db_user:
        raise HTTPException(status_code=404, detail="User not found")
    
    if update_data.name:
        db_user.name = update_data.name
    if update_data.password:
        from app.core import security
        db_user.password = security.get_password_hash(update_data.password)
        
    db.commit()
    db.refresh(db_user)
    return db_user

@router.get("/me", response_model=schemas.user.UserResponse)
def get_my_profile(db: Session = Depends(get_db), current_user: dict = Depends(get_current_user)):
    db_user = db.query(models.user.User).filter(models.user.User.id == current_user.get("id")).first()
    if not db_user:
        raise HTTPException(status_code=404, detail="User not found")
    return db_user
