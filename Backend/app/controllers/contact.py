from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List
from app.database import get_db
from app import models, schemas
from app.core.security import get_current_user_optional, get_current_admin

router = APIRouter(prefix="/api/queries", tags=["queries"])

@router.post("/", response_model=schemas.contact.ContactQueryResponse)
def submit_query(query: schemas.contact.ContactQueryCreate, db: Session = Depends(get_db), current_user: dict = Depends(get_current_user_optional)):
    user_id = current_user.get("id") if current_user and current_user.get("role") == "user" else None
    
    db_query = models.contact.ContactQuery(
        user_id=user_id,
        name=query.name,
        email=query.email,
        subject=query.subject,
        message=query.message,
    )
    db.add(db_query)
    db.commit()
    db.refresh(db_query)
    return db_query

@router.get("/", response_model=List[schemas.contact.ContactQueryResponse])
def get_all_queries(skip: int = 0, limit: int = 100, db: Session = Depends(get_db), admin: dict = Depends(get_current_admin)):
    queries = db.query(models.contact.ContactQuery).order_by(models.contact.ContactQuery.created_at.desc()).offset(skip).limit(limit).all()
    return queries

@router.patch("/{query_id}/resolve", response_model=schemas.contact.ContactQueryResponse)
def resolve_query(query_id: int, db: Session = Depends(get_db), admin: dict = Depends(get_current_admin)):
    db_query = db.query(models.contact.ContactQuery).filter(models.contact.ContactQuery.id == query_id).first()
    if not db_query:
        raise HTTPException(status_code=404, detail="Query not found")
    
    db_query.status = "resolved"
    db.commit()
    db.refresh(db_query)
    return db_query

@router.delete("/{query_id}", status_code=204)
def delete_query(query_id: int, db: Session = Depends(get_db), admin: dict = Depends(get_current_admin)):
    db_query = db.query(models.contact.ContactQuery).filter(models.contact.ContactQuery.id == query_id).first()
    if not db_query:
        raise HTTPException(status_code=404, detail="Query not found")
    db.delete(db_query)
    db.commit()
    return None
