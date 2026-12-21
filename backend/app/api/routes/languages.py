from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.database.models import Language, ProviderLanguageCapability, TranslationProvider
from app.schemas.schemas import CapabilityMatrixEntry, LanguageResponse
from app.services.language_service import check_direction_availability, list_languages

router = APIRouter(tags=["Languages & Capabilities"])


@router.get("/languages", response_model=list[LanguageResponse])
def get_languages(
    q: Optional[str] = Query(default=None, description="Search by English name, native name, alias, code, or script."),
    feature: Optional[str] = Query(default=None),
    direction: Optional[str] = Query(default=None, pattern="^(ltr|rtl)$"),
    verified_only: bool = Query(default=False),
    db: Session = Depends(get_db),
):
    return list_languages(
        db=db,
        query=q,
        feature=feature,
        direction=direction,
        verified_only=verified_only,
    )


@router.get("/languages/search", response_model=list[LanguageResponse])
def search_languages(
    q: str = Query(min_length=1),
    feature: Optional[str] = Query(default=None),
    verified_only: bool = Query(default=False),
    db: Session = Depends(get_db),
):
    return list_languages(
        db=db,
        query=q,
        feature=feature,
        verified_only=verified_only,
    )


@router.get("/capabilities")
@router.get("/languages/capabilities")
def get_capabilities(
    source: Optional[str] = Query(default=None),
    target: Optional[str] = Query(default=None),
    feature: str = Query(default="text"),
    provider: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    if source and target:
        return check_direction_availability(db, source, target, feature)

    providers = db.scalars(select(TranslationProvider).order_by(TranslationProvider.priority.asc())).all()
    prov_by_id = {p.id: p.slug for p in providers}
    stmt = select(ProviderLanguageCapability, Language.code).join(
        Language, ProviderLanguageCapability.language_id == Language.id
    )
    if provider:
        target_prov = next((p for p in providers if p.slug == provider), None)
        if target_prov:
            stmt = stmt.where(ProviderLanguageCapability.provider_id == target_prov.id)
    if feature:
        stmt = stmt.where(ProviderLanguageCapability.feature == feature)

    rows = db.execute(stmt).all()
    entries = [
        CapabilityMatrixEntry(
            language_code=lang_code,
            provider_slug=prov_by_id.get(cap.provider_id, "unknown"),
            feature=cap.feature,
            supports_source=cap.supports_source,
            supports_target=cap.supports_target,
            is_verified=cap.is_verified,
            quality_status=cap.quality_status,
            checked_at=cap.checked_at,
        )
        for cap, lang_code in rows
    ]
    total_languages = db.query(Language).filter(Language.is_active == True).count()  # noqa: E712
    enabled_providers = [p.slug for p in providers if p.is_enabled]
    return {
        "catalogue_total": total_languages,
        "enabled_providers": enabled_providers,
        "verified_capability_records": len(entries),
        "matrix": [e.model_dump() for e in entries],
    }
