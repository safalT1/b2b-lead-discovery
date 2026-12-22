"""Password hashing, JWT tokens and role-based access."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.cache import get_or_set, invalidate
from app.config import get_settings
from app.db import get_db
from app.models import Role, User

ALGORITHM = "HS256"
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/token")


def hash_password(password: str) -> str:
    # bcrypt only uses the first 72 bytes; truncate explicitly to avoid ValueError.
    return bcrypt.hashpw(password.encode()[:72], bcrypt.gensalt()).decode()


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode()[:72], hashed.encode())
    except ValueError:
        return False


def create_access_token(user: User) -> str:
    s = get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user.id),
        "role": user.role,
        "iat": now,
        "exp": now + timedelta(minutes=s.access_token_minutes),
    }
    return jwt.encode(payload, s.secret_key, algorithm=ALGORITHM)


def get_current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)) -> User:
    creds_exc = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired token",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, get_settings().secret_key, algorithms=[ALGORITHM])
        user_id = int(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise creds_exc from None
    # One round trip per request to fetch the user adds ~175 ms against a remote
    # Supabase database, so cache a plain snapshot briefly. Write endpoints that
    # change a user call ``invalidate_user_cache`` to make it effective at once.
    user = get_or_set(f"user:{user_id}", 30.0, lambda: _user_snapshot(db.get(User, user_id)))
    if user is None or not user.is_active:
        invalidate(f"user:{user_id}")
        raise creds_exc
    return user  # type: ignore[return-value]


def _user_snapshot(user: User | None) -> SimpleNamespace | None:
    """Detached copy of the user fields the API needs (safe to cache and share)."""
    if user is None:
        return None
    return SimpleNamespace(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        is_active=user.is_active,
    )


def invalidate_user_cache(user_id: int | None = None) -> None:
    """Drop the cached user record after a profile, role or password change."""
    if user_id is None:
        invalidate("user:")
    else:
        invalidate(f"user:{user_id}")


_ROLE_RANK = {Role.viewer.value: 0, Role.sales.value: 1, Role.admin.value: 2}


def require_role(minimum: Role):
    """Dependency factory: user must have at least `minimum` role."""

    def _dep(user: User = Depends(get_current_user)) -> User:
        if _ROLE_RANK.get(user.role, -1) < _ROLE_RANK[minimum.value]:
            raise HTTPException(status_code=403, detail="Insufficient permissions")
        return user

    return _dep


def ensure_admin_user(db: Session) -> None:
    """Create the bootstrap admin on first start if no users exist."""
    s = get_settings()
    if db.scalar(select(User.id).limit(1)) is not None:
        return
    db.add(
        User(
            email=s.admin_email.lower(),
            full_name="Administrator",
            password_hash=hash_password(s.admin_password),
            role=Role.admin.value,
        )
    )
    try:
        db.commit()
    except IntegrityError:
        # Several API processes start at once; another one created the admin first.
        db.rollback()
