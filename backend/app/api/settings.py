"""Field configuration and system settings API."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import FieldConfig, User
from app.schemas import FieldConfigIn, FieldConfigOut, FieldDefinitionOut
from app.security import get_current_user
from app.services.discovery.sources import SOURCES
from app.services.fields import (
    FIELD_DEFINITIONS,
    get_default_collection_fields,
    get_default_display_fields,
    get_default_export_fields,
    sanitize_field_selection,
)

router = APIRouter(prefix="/api/settings", tags=["settings"])


def _get_or_create_user_config(db: Session, user_id: int) -> tuple[list[str], list[str], list[str]]:
    cfg = db.scalar(select(FieldConfig).where(FieldConfig.user_id == user_id))
    if cfg is None:
        return (
            get_default_collection_fields(),
            get_default_display_fields(),
            get_default_export_fields(),
        )
    return (
        sanitize_field_selection(cfg.collection_fields, get_default_collection_fields),
        sanitize_field_selection(cfg.display_fields, get_default_display_fields),
        sanitize_field_selection(cfg.export_fields, get_default_export_fields),
    )


@router.get("/fields", response_model=FieldConfigOut)
def get_field_settings(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> FieldConfigOut:
    coll, disp, expo = _get_or_create_user_config(db, user.id)
    defs = [FieldDefinitionOut(**f) for f in FIELD_DEFINITIONS]
    return FieldConfigOut(
        collection_fields=coll,
        display_fields=disp,
        export_fields=expo,
        definitions=defs,
    )


@router.put("/fields", response_model=FieldConfigOut)
def update_field_settings(
    body: FieldConfigIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> FieldConfigOut:
    cfg = db.scalar(select(FieldConfig).where(FieldConfig.user_id == user.id))
    if cfg is None:
        cfg = FieldConfig(
            user_id=user.id,
            collection_fields=get_default_collection_fields(),
            display_fields=get_default_display_fields(),
            export_fields=get_default_export_fields(),
        )
        db.add(cfg)

    if body.collection_fields is not None:
        cfg.collection_fields = sanitize_field_selection(
            body.collection_fields, get_default_collection_fields
        )
    if body.display_fields is not None:
        cfg.display_fields = sanitize_field_selection(
            body.display_fields, get_default_display_fields
        )
    if body.export_fields is not None:
        cfg.export_fields = sanitize_field_selection(
            body.export_fields, get_default_export_fields
        )

    db.commit()
    db.refresh(cfg)

    defs = [FieldDefinitionOut(**f) for f in FIELD_DEFINITIONS]
    return FieldConfigOut(
        collection_fields=list(cfg.collection_fields),
        display_fields=list(cfg.display_fields),
        export_fields=list(cfg.export_fields),
        definitions=defs,
    )


@router.post("/fields/reset", response_model=FieldConfigOut)
def reset_field_settings(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> FieldConfigOut:
    cfg = db.scalar(select(FieldConfig).where(FieldConfig.user_id == user.id))
    if cfg is not None:
        cfg.collection_fields = get_default_collection_fields()
        cfg.display_fields = get_default_display_fields()
        cfg.export_fields = get_default_export_fields()
        db.commit()

    defs = [FieldDefinitionOut(**f) for f in FIELD_DEFINITIONS]
    return FieldConfigOut(
        collection_fields=get_default_collection_fields(),
        display_fields=get_default_display_fields(),
        export_fields=get_default_export_fields(),
        definitions=defs,
    )


@router.get("/sources")
def get_sources_overview(
    _: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    """Return overview of all extraction sources, their configured status and capabilities."""
    info = [
        {
            "id": "osm",
            "name": "OpenStreetMap Places",
            "description": "Free global community business registry and geographical directory.",
            "is_configured": SOURCES["osm"].is_configured(),
            "requires_api_key": False,
            "cost": "Free",
            "direct_fields": ["name", "website", "phone", "address", "city", "country"],
            "requires_location": True,
            "notes": "Fast and open. Requires target country or city.",
        },
        {
            "id": "wikidata",
            "name": "Wikidata Knowledge Graph",
            "description": "Free open structured company directory via SPARQL (official websites & HQs).",
            "is_configured": SOURCES["wikidata"].is_configured(),
            "requires_api_key": False,
            "cost": "Free",
            "direct_fields": ["name", "website", "city", "country"],
            "requires_location": False,
            "notes": "100% free open data. Best for medium/large registered organizations.",
        },
        {
            "id": "manual",
            "name": "Manual / CSV Seed Websites",
            "description": "Custom website and domain list provided directly by your sales team.",
            "is_configured": SOURCES["manual"].is_configured(),
            "requires_api_key": False,
            "cost": "Free",
            "direct_fields": ["website", "name", "country"],
            "requires_location": False,
            "notes": "Target custom lists of domains directly for deep contact extraction.",
        },
        {
            "id": "geoapify",
            "name": "Geoapify Places API",
            "description": "Commercial global places and points-of-interest directory with generous free tier.",
            "is_configured": SOURCES["geoapify"].is_configured(),
            "requires_api_key": True,
            "cost": "Free tier (3,000 credits/day) & Paid",
            "direct_fields": ["name", "website", "phone", "address", "city", "country"],
            "requires_location": True,
            "notes": "Set GEOAPIFY_API_KEY in .env to activate.",
        },
        {
            "id": "google_places",
            "name": "Google Places API (New)",
            "description": "Google Maps business database with real-time business operational status.",
            "is_configured": SOURCES["google_places"].is_configured(),
            "requires_api_key": True,
            "cost": "Paid per request",
            "direct_fields": ["name", "website", "phone", "address", "city", "country", "business_status"],
            "requires_location": True,
            "notes": "Set GOOGLE_PLACES_API_KEY in .env to activate.",
        },
    ]
    return info
