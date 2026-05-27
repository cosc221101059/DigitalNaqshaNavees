from pydantic import BaseModel, EmailStr
from typing import Optional

class AdminBase(BaseModel):
    name: str
    email: EmailStr
    role: Optional[str] = 'admin'

class AdminCreate(AdminBase):
    password: str

class AdminResponse(AdminBase):
    id: int

    class Config:
        from_attributes = True
