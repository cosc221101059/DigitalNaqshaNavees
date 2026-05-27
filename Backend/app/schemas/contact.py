from pydantic import BaseModel, EmailStr
from typing import Optional
from datetime import datetime

class ContactQueryBase(BaseModel):
    name: str
    email: EmailStr
    subject: Optional[str] = None
    message: str

class ContactQueryCreate(ContactQueryBase):
    pass

class ContactQueryResponse(ContactQueryBase):
    id: int
    user_id: Optional[int] = None
    status: str
    created_at: datetime

    class Config:
        from_attributes = True
