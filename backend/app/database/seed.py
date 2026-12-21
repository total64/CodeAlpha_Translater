from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.models import (
    Language,
    LanguageAlias,
    TranslationProvider,
)
from app.database.seed_languages import GLOBAL_LANGUAGES

PROVIDERS_SEED = [
    {
        "slug": "google_cloud",
        "name": "Google Cloud Translation API",
        "provider_type": "cloud_api",
        "priority": 10,
        "supported_features": ["text", "detect", "document"],
        "privacy_summary": "Cloud DPA; customer content is not used to train Google foundation models.",
        "pricing_notes": "Pay-as-you-go per character (free monthly quota tier available).",
        "docs_url": "https://cloud.google.com/translate/docs",
    },
    {
        "slug": "azure",
        "name": "Microsoft Azure AI Translator",
        "provider_type": "cloud_api",
        "priority": 20,
        "supported_features": ["text", "detect", "document"],
        "privacy_summary": "Enterprise DPA; eligible tiers support no-trace zero data retention.",
        "pricing_notes": "Free F0 tier (2M chars/month) plus pay-as-you-go S1.",
        "docs_url": "https://learn.microsoft.com/en-us/azure/ai-services/translator/",
    },
    {
        "slug": "deepl",
        "name": "DeepL API",
        "provider_type": "cloud_api",
        "priority": 30,
        "supported_features": ["text", "document"],
        "privacy_summary": "DeepL Pro guarantees texts are deleted immediately after translation.",
        "pricing_notes": "API Free tier (500k chars/month) or API Pro per million characters.",
        "docs_url": "https://developers.deepl.com/docs",
    },
    {
        "slug": "amazon",
        "name": "Amazon Translate",
        "provider_type": "cloud_api",
        "priority": 40,
        "supported_features": ["text", "document"],
        "privacy_summary": "AWS DPA; supports opt-out from content improvement.",
        "pricing_notes": "Free tier for 12 months (2M chars/month), then per million characters.",
        "docs_url": "https://docs.aws.amazon.com/translate/",
    },
    {
        "slug": "libretranslate",
        "name": "LibreTranslate (Self-Hosted)",
        "provider_type": "self_hosted",
        "priority": 50,
        "supported_features": ["text", "detect"],
        "privacy_summary": "Self-hosted open-source engine; zero external data egress when run locally.",
        "pricing_notes": "Free self-hosted (AGPL-3.0); compute costs only.",
        "docs_url": "https://docs.libretranslate.com/",
    },
    {
        "slug": "google_web",
        "name": "Google Translate (Live Web Engine)",
        "provider_type": "public_api",
        "priority": 60,
        "supported_features": ["text", "detect"],
        "privacy_summary": "Live zero-key translation fallback supporting auto-detect and broad global coverage. Use commercial API keys for strict enterprise DPA.",
        "pricing_notes": "Free live endpoint (default fallback when commercial keys are not set).",
        "docs_url": "https://cloud.google.com/translate/docs",
    },
    {
        "slug": "mymemory",
        "name": "MyMemory Public API",
        "provider_type": "public_api",
        "priority": 90,
        "supported_features": ["text"],
        "privacy_summary": "Public fallback tier. Do not send confidential or sensitive text.",
        "pricing_notes": "Free low-quota public REST endpoint.",
        "docs_url": "https://mymemory.translated.net/doc/spec.php",
    },
]


def seed_database(db: Session) -> dict[str, int]:
    settings = get_settings()
    counts = {"languages": 0, "providers": 0}

    # 1. Languages (237 global BCP 47 entries)
    existing_codes = set(db.scalars(select(Language.code)).all())
    for code, iso1, iso3, display_name, native_name, script, direction, family, aliases in GLOBAL_LANGUAGES:
        if code in existing_codes:
            continue
        lang = Language(
            code=code,
            iso_639_1=iso1,
            iso_639_3=iso3,
            display_name=display_name,
            native_name=native_name,
            script=script,
            direction=direction,
            family=family,
            is_active=True,
            quality_status="unverified",
        )
        db.add(lang)
        db.flush()
        seen_aliases = set()
        for alias in aliases:
            a = alias.strip()
            if a and a.lower() not in seen_aliases:
                seen_aliases.add(a.lower())
                db.add(LanguageAlias(language_id=lang.id, alias=a, alias_type="common"))
        counts["languages"] += 1

    # 2. Providers
    provider_configured_map = {
        "google_cloud": (
            settings.google_cloud_translate_enabled,
            bool(settings.google_translate_api_key or (settings.google_cloud_project_id and settings.google_application_credentials)),
        ),
        "azure": (settings.azure_translator_enabled, bool(settings.azure_translator_key)),
        "deepl": (settings.deepl_enabled, bool(settings.deepl_api_key)),
        "amazon": (settings.amazon_translate_enabled, bool(settings.aws_access_key_id and settings.aws_secret_access_key)),
        "libretranslate": (settings.libretranslate_enabled, bool(settings.libretranslate_url)),
        "google_web": (settings.google_web_translate_enabled, True),
        "mymemory": (settings.mymemory_enabled, True),
    }
    for pdata in PROVIDERS_SEED:
        enabled, configured = provider_configured_map.get(pdata["slug"], (False, False))
        existing = db.scalar(select(TranslationProvider).where(TranslationProvider.slug == pdata["slug"]))
        if not existing:
            db.add(
                TranslationProvider(
                    **pdata,
                    is_enabled=enabled and configured,
                    is_configured=configured,
                    health_status="healthy" if (pdata["slug"] in ("google_web", "mymemory") and enabled) else ("unknown" if (enabled and configured) else "unconfigured"),
                )
            )
            counts["providers"] += 1
        else:
            existing.is_configured = configured
            existing.supported_features = pdata["supported_features"]
            if not configured:
                existing.is_enabled = False
                existing.health_status = "unconfigured"
            elif pdata["slug"] in ("google_web", "mymemory") and enabled:
                existing.is_enabled = True
                if existing.health_status == "unconfigured":
                    existing.health_status = "healthy"

    db.commit()
    return counts
