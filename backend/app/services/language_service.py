from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import NotFoundError, ProviderNotConfiguredError
from app.database.models import (
    Language,
    LanguageAlias,
    LanguageDirectionCapability,
    ProviderLanguageCapability,
    TranslationProvider,
)
from app.providers.registry import provider_registry
from app.schemas.schemas import LanguageCapabilitySummary, LanguageResponse
from app.services.speech_service import is_language_tts_supported_cached


def _build_language_response(
    lang: Language,
    cap_rows: list[ProviderLanguageCapability],
    enabled_provider_ids: dict[str, str],
) -> LanguageResponse:
    summary = LanguageCapabilitySummary()
    providers: set[str] = set()
    for cap in cap_rows:
        if cap.provider_id not in enabled_provider_ids or not cap.is_verified:
            continue
        providers.add(enabled_provider_ids[cap.provider_id])
        feat = cap.feature
        if hasattr(summary, feat):
            setattr(summary, feat, True)
            if feat == "stt" and summary.text:
                summary.conversation = True

    # Reflect verified live Edge Neural TTS availability honestly when voice cache is loaded
    live_tts = is_language_tts_supported_cached(lang.code)
    if live_tts is True:
        summary.tts = True
    elif live_tts is False and not any(c.feature == "tts" and c.is_verified for c in cap_rows):
        summary.tts = False

    return LanguageResponse(
        id=lang.id,
        code=lang.code,
        iso_639_1=lang.iso_639_1,
        iso_639_3=lang.iso_639_3,
        display_name=lang.display_name,
        native_name=lang.native_name,
        script=lang.script,
        direction=lang.direction,
        region_or_variant=lang.region_or_variant,
        family=lang.family,
        aliases=[a.alias for a in lang.aliases],
        quality_status=lang.quality_status,
        quality_notes=lang.quality_notes,
        capabilities=summary,
        providers=sorted(providers),
    )


def list_languages(
    db: Session,
    query: Optional[str] = None,
    feature: Optional[str] = None,
    direction: Optional[str] = None,
    verified_only: bool = False,
) -> list[LanguageResponse]:
    stmt = (
        select(Language)
        .where(Language.is_active == True)  # noqa: E712
        .options(selectinload(Language.aliases), selectinload(Language.provider_capabilities))
        .order_by(Language.display_name.asc())
    )
    if direction in ("ltr", "rtl"):
        stmt = stmt.where(Language.direction == direction)

    if query and query.strip():
        q = f"%{query.strip().lower()}%"
        alias_subq = (
            select(LanguageAlias.language_id)
            .where(func.lower(LanguageAlias.alias).like(q))
            .subquery()
        )
        stmt = stmt.where(
            or_(
                func.lower(Language.display_name).like(q),
                func.lower(Language.native_name).like(q),
                func.lower(Language.code).like(q),
                func.lower(Language.iso_639_1).like(q),
                func.lower(Language.iso_639_3).like(q),
                func.lower(Language.script).like(q),
                Language.id.in_(select(alias_subq.c.language_id)),
            )
        )

    langs = db.scalars(stmt).all()
    enabled_providers = db.scalars(
        select(TranslationProvider).where(TranslationProvider.is_enabled == True)  # noqa: E712
    ).all()
    enabled_map = {p.id: p.slug for p in enabled_providers}

    responses = [
        _build_language_response(lang, lang.provider_capabilities, enabled_map)
        for lang in langs
    ]

    if verified_only:
        responses = [r for r in responses if r.providers]
    if feature and feature in ("text", "detect", "document", "ocr", "stt", "tts", "conversation"):
        if verified_only:
            responses = [r for r in responses if getattr(r.capabilities, feature, False)]

    return responses


def get_language_by_code(db: Session, code: str) -> Optional[Language]:
    return db.scalar(select(Language).where(func.lower(Language.code) == code.lower()))


async def sync_provider_capabilities(db: Session, provider_slug: str) -> dict:
    prov = db.scalar(select(TranslationProvider).where(TranslationProvider.slug == provider_slug))
    if not prov:
        raise NotFoundError(f"Provider '{provider_slug}' not found.")
    adapter = provider_registry.get(provider_slug)
    if not adapter or not adapter.is_configured():
        raise ProviderNotConfiguredError(
            f"Provider '{provider_slug}' is not configured with credentials in environment variables."
        )

    supported = await adapter.list_supported_languages()
    now = datetime.now(timezone.utc)
    synced_count = 0

    for item in supported:
        lang = get_language_by_code(db, item.code)
        if not lang:
            lang = Language(
                code=item.code,
                iso_639_1=item.code.split("-")[0][:2] if len(item.code.split("-")[0]) == 2 else None,
                display_name=item.name,
                native_name=item.name,
                script="Latin",
                direction="ltr",
                quality_status="verified",
                last_verified_at=now,
            )
            db.add(lang)
            db.flush()
        else:
            lang.quality_status = "verified"
            lang.last_verified_at = now

        for feat in item.features:
            existing = db.scalar(
                select(ProviderLanguageCapability).where(
                    ProviderLanguageCapability.provider_id == prov.id,
                    ProviderLanguageCapability.language_id == lang.id,
                    ProviderLanguageCapability.feature == feat,
                )
            )
            if existing:
                existing.provider_language_code = item.provider_code
                existing.supports_source = item.supports_source
                existing.supports_target = item.supports_target
                existing.is_verified = True
                existing.quality_status = "verified"
                existing.checked_at = now
            else:
                db.add(
                    ProviderLanguageCapability(
                        provider_id=prov.id,
                        language_id=lang.id,
                        provider_language_code=item.provider_code,
                        feature=feat,
                        supports_source=item.supports_source,
                        supports_target=item.supports_target,
                        is_verified=True,
                        quality_status="verified",
                        checked_at=now,
                    )
                )
            synced_count += 1

    prov.last_sync_at = now
    prov.health_status = "healthy"
    prov.last_error = None
    db.commit()
    return {
        "provider": provider_slug,
        "languages_discovered": len(supported),
        "capability_records_updated": synced_count,
        "synced_at": now.isoformat(),
    }


def check_direction_availability(
    db: Session, source_code: str, target_code: str, feature: str = "text"
) -> dict:
    enabled = db.scalars(
        select(TranslationProvider).where(TranslationProvider.is_enabled == True)  # noqa: E712
    ).all()
    if not enabled:
        return {
            "source_language": source_code,
            "target_language": target_code,
            "feature": feature,
            "available": False,
            "providers": [],
            "reason": "No translation provider is currently configured or enabled.",
        }

    available_providers: list[str] = []
    for prov in enabled:
        if feature not in (prov.supported_features or []):
            continue
        explicit = db.scalar(
            select(LanguageDirectionCapability).where(
                LanguageDirectionCapability.provider_id == prov.id,
                func.lower(LanguageDirectionCapability.source_code) == source_code.lower(),
                func.lower(LanguageDirectionCapability.target_code) == target_code.lower(),
                LanguageDirectionCapability.feature == feature,
            )
        )
        if explicit is not None:
            if explicit.is_supported and explicit.is_verified:
                available_providers.append(prov.slug)
            continue

        any_caps = db.scalar(
            select(ProviderLanguageCapability.id)
            .where(ProviderLanguageCapability.provider_id == prov.id)
            .limit(1)
        )
        if any_caps is None:
            available_providers.append(prov.slug)
            continue

        tgt = get_language_by_code(db, target_code)
        src = None if source_code == "auto" else get_language_by_code(db, source_code)
        if tgt and db.scalar(
            select(ProviderLanguageCapability.id).where(
                ProviderLanguageCapability.provider_id == prov.id,
                ProviderLanguageCapability.language_id == tgt.id,
                ProviderLanguageCapability.feature == feature,
                ProviderLanguageCapability.supports_target == True,  # noqa: E712
                ProviderLanguageCapability.is_verified == True,  # noqa: E712
            )
        ):
            if source_code == "auto" or (
                src
                and db.scalar(
                    select(ProviderLanguageCapability.id).where(
                        ProviderLanguageCapability.provider_id == prov.id,
                        ProviderLanguageCapability.language_id == src.id,
                        ProviderLanguageCapability.feature == feature,
                        ProviderLanguageCapability.supports_source == True,  # noqa: E712
                        ProviderLanguageCapability.is_verified == True,  # noqa: E712
                    )
                )
            ):
                available_providers.append(prov.slug)

    return {
        "source_language": source_code,
        "target_language": target_code,
        "feature": feature,
        "available": bool(available_providers),
        "providers": available_providers,
        "reason": None if available_providers else "Direction not verified by any enabled provider.",
    }
