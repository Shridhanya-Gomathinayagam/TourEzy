from datetime import datetime, timedelta, timezone
from typing import Optional
from jose import JWTError, jwt
from passlib.context import CryptContext
import bcrypt
from fastapi import HTTPException, status
import hashlib
import secrets
import re
from .config import settings

# Keep pwd_context for verification to preserve passlib features
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    if not hashed_password:
        return False
    # Prefer direct bcrypt check to avoid passlib backend import/version issues
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), hashed_password.encode("utf-8"))
    except Exception:
        try:
            return pwd_context.verify(plain_password, hashed_password)
        except Exception:
            return False


def get_password_hash(password: str) -> str:
    """Hash a password using bcrypt with a strict 72-byte guard.

    Raises ValueError if the UTF-8 encoded password exceeds 72 bytes so callers
    can handle this condition explicitly (service layer -> HTTPException).
    """
    password_bytes = password.encode("utf-8")

    # HARD GUARD: bcrypt crashes on inputs >72 bytes — raise ValueError instead
    if len(password_bytes) > 72:
        raise ValueError("Password too long (max 72 bytes)")

    return bcrypt.hashpw(password_bytes, bcrypt.gensalt()).decode("utf-8")

def validate_password_strength(password: str) -> None:
    if len(password) < settings.PASSWORD_MIN_LENGTH:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Password must be at least {settings.PASSWORD_MIN_LENGTH} characters long",
        )

    # Bcrypt has a maximum of 72 bytes
    if len(password.encode("utf-8")) > 72:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password cannot be longer than 72 bytes (approximately 72 characters)",
        )

    complexity_checks = [
        r"[A-Z]",
        r"[a-z]",
        r"[0-9]",
        r"[^A-Za-z0-9]",
    ]
    if not all(re.search(check, password) for check in complexity_checks):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password must include uppercase, lowercase, number, and special character",
        )


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None, jti: Optional[str] = None):
    to_encode = data.copy()
    to_encode.update({"type": "access"})
    to_encode.update({"jti": jti or generate_token_id()})
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
    return encoded_jwt


def create_refresh_token(data: dict, expires_delta: Optional[timedelta] = None, jti: Optional[str] = None):
    to_encode = data.copy()
    to_encode.update({"type": "refresh"})
    to_encode.update({"jti": jti or generate_token_id()})
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)

def verify_token(token: str) -> dict:
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        return payload
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )


def generate_token_id() -> str:
    return secrets.token_urlsafe(24)


def generate_secure_token() -> str:
    return secrets.token_urlsafe(48)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def generate_otp() -> str:
    """Cryptographically secure 6-digit OTP."""
    return "".join(str(secrets.randbelow(10)) for _ in range(6))


def hash_otp(otp: str) -> str:
    return hashlib.sha256(otp.encode("utf-8")).hexdigest()