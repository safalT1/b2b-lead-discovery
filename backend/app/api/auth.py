"""Authentication and user management."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Role, User
from app.schemas import Token, UserCreate, UserOut, UserUpdate
from app.security import (
    create_access_token,
    get_current_user,
    hash_password,
    invalidate_user_cache,
    require_role,
    verify_password,
)

router = APIRouter(prefix="/api", tags=["auth"])


@router.post("/auth/token", response_model=Token)
def login(form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)) -> Token:
    user = db.scalar(select(User).where(User.email == form.username.lower().strip()))
    # Same error for unknown user / wrong password to avoid user enumeration.
    if user is None or not verify_password(form.password, user.password_hash) or not user.is_active:
        raise HTTPException(status_code=401, detail="Incorrect email or password")
    return Token(access_token=create_access_token(user))


@router.get("/auth/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)) -> User:
    return user


@router.get("/users", response_model=list[UserOut])
def list_users(db: Session = Depends(get_db), _: User = Depends(get_current_user)) -> list[User]:
    return list(db.scalars(select(User).order_by(User.id)).all())


@router.post("/users", response_model=UserOut, status_code=201)
def create_user(body: UserCreate, db: Session = Depends(get_db), _: User = Depends(require_role(Role.admin))) -> User:
    if db.scalar(select(User).where(User.email == body.email.lower())):
        raise HTTPException(status_code=409, detail="User with this email already exists")
    u = User(email=body.email.lower(), full_name=body.full_name, password_hash=hash_password(body.password),
             role=body.role.value)
    db.add(u)
    db.commit()
    db.refresh(u)
    invalidate_user_cache()
    return u


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(user_id: int, body: UserUpdate, db: Session = Depends(get_db),
                admin: User = Depends(require_role(Role.admin))) -> User:
    u = db.get(User, user_id)
    if u is None:
        raise HTTPException(status_code=404, detail="User not found")
    if u.id == admin.id and (body.is_active is False or (body.role and body.role != Role.admin)):
        raise HTTPException(status_code=400, detail="You cannot deactivate or demote yourself")
    if body.full_name is not None:
        u.full_name = body.full_name
    if body.password:
        u.password_hash = hash_password(body.password)
    if body.role is not None:
        u.role = body.role.value
    if body.is_active is not None:
        u.is_active = body.is_active
    db.commit()
    db.refresh(u)
    invalidate_user_cache(user_id)
    return u
