"""Opt-out / suppression list management."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.cache import invalidate, invalidate_dashboard
from app.db import get_db
from app.models import Contact, ContactType, Role, Suppression, User
from app.schemas import SuppressionCreate, SuppressionOut
from app.security import get_current_user, require_role
from app.services.normalize import InvalidURL, domain_of

router = APIRouter(prefix="/api/suppression", tags=["suppression"])


@router.get("", response_model=list[SuppressionOut])
def list_suppression(db: Session = Depends(get_db), _: User = Depends(get_current_user)) -> list[Suppression]:
    return list(db.scalars(select(Suppression).order_by(Suppression.id.desc()).limit(5000)).all())


@router.post("", response_model=SuppressionOut, status_code=201)
def add_suppression(body: SuppressionCreate, db: Session = Depends(get_db),
                    _: User = Depends(require_role(Role.sales))) -> Suppression:
    v = body.value.strip().lower()
    if "@" in v:
        kind = "email"
    else:
        try:
            v, kind = domain_of(v), "domain"
        except (InvalidURL, ValueError):
            raise HTTPException(status_code=422, detail="Enter an email address or a domain") from None
    if db.scalar(select(Suppression).where(Suppression.value == v)):
        raise HTTPException(status_code=409, detail="Already suppressed")
    s = Suppression(kind=kind, value=v, reason=body.reason)
    db.add(s)
    # Remove stored copies of a suppressed email immediately (data minimisation).
    if kind == "email":
        db.execute(delete(Contact).where(Contact.type == ContactType.email.value, Contact.value == v))
    db.commit()
    db.refresh(s)
    invalidate("suppression")
    invalidate_dashboard()
    return s


@router.delete("/{sid}", status_code=204)
def remove_suppression(sid: int, db: Session = Depends(get_db), _: User = Depends(require_role(Role.admin))) -> None:
    s = db.get(Suppression, sid)
    if s is None:
        raise HTTPException(status_code=404, detail="Not found")
    db.delete(s)
    db.commit()
    invalidate("suppression")
    invalidate_dashboard()
