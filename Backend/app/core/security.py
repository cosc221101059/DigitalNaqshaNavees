import os
from datetime import datetime, timedelta
from typing import Optional
from jose import jwt, JWTError, ExpiredSignatureError
from passlib.context import CryptContext
from fastapi import Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login", auto_error=False)

SECRET_KEY = os.getenv("SECRET_KEY", "your-super-secret-key-change-this-in-production")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24 * 7

pwd_context = CryptContext(schemes=["pbkdf2_sha256"], deprecated="auto")

def verify_password(plain_password, hashed_password):
    return pwd_context.verify(plain_password, hashed_password)

def get_password_hash(password):
    return pwd_context.hash(password)

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None):
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.utcnow() + expires_delta
    else:
        expire = datetime.utcnow() + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
    return encoded_jwt

_ALLOWED_ROLES = frozenset({"user", "admin", "superadmin"})


def _normalize_role(role: Optional[str], *, default: str = "user") -> str:
    cleaned = (role or default).strip().lower()
    return cleaned if cleaned in _ALLOWED_ROLES else default


def decode_token(token: str):
    """Decode JWT. Returns dict payload, or None if invalid."""
    try:
        return jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except ExpiredSignatureError:
        return None
    except JWTError:
        return None


def decode_token_or_raise(token: str) -> dict:
    """Decode JWT; raise HTTPException with a clear message on failure."""
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except ExpiredSignatureError:
        raise HTTPException(
            status_code=401,
            detail="Session expired. Please log in again.",
        )
    except JWTError:
        raise HTTPException(
            status_code=401,
            detail="Invalid session. Please log in again.",
        )
    if not payload:
        raise HTTPException(status_code=401, detail="Invalid session. Please log in again.")
    payload["role"] = _normalize_role(payload.get("role"))
    return payload

def get_current_user_optional(token: Optional[str] = Depends(oauth2_scheme)):
    if not token:
        return None
    return decode_token(token)

def get_current_user(token: str = Depends(oauth2_scheme)):
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    payload = decode_token_or_raise(token)
    # Tokens issued before `role` was stored still carry sub/id — treat as user.
    if payload.get("role") not in _ALLOWED_ROLES:
        raise HTTPException(status_code=403, detail="Not enough privileges")
    return payload

def get_current_admin(token: str = Depends(oauth2_scheme)):
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    payload = decode_token_or_raise(token)
    if payload.get("role") not in ("admin", "superadmin"):
        raise HTTPException(status_code=403, detail="Not enough privileges")
    return payload
