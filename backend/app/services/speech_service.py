from __future__ import annotations

import base64
import html
import logging
import time
import uuid
from datetime import datetime, timedelta, timezone
from importlib.util import find_spec
from pathlib import Path
from typing import Optional

import httpx
from fastapi import UploadFile
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import (
    AppError,
    NotFoundError,
    ProviderNotConfiguredError,
    ProviderUnavailableError,
    UnsupportedCapabilityError,
    ValidationAppError,
)
from app.database.models import UploadedFile
from app.providers.http_utils import send_with_backoff
from app.services.document_service import save_upload_record
from app.services.provider_router import provider_router
from app.utils.text_processing import prepare_text_for_tts, split_preserving_separators

logger = logging.getLogger(__name__)

ALLOWED_AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".webm", ".ogg", ".flac"}
ALLOWED_AUDIO_MIMES = {
    "audio/mpeg",
    "audio/mp3",
    "audio/wav",
    "audio/x-wav",
    "audio/wave",
    "audio/mp4",
    "audio/m4a",
    "audio/x-m4a",
    "audio/webm",
    "video/webm",
    "audio/ogg",
    "audio/flac",
    "application/octet-stream",
}

_VOICE_CACHE: list[dict] = []
_VOICE_CACHE_TS: float = 0.0
_VOICE_CACHE_TTL_SECONDS: float = 3600.0
_AZURE_VOICE_CACHE: list[dict] = []
_AZURE_VOICE_CACHE_TS: float = 0.0
_GOOGLE_VOICE_CACHE: list[dict] = []
_GOOGLE_VOICE_CACHE_TS: float = 0.0
_TTS_PROVIDER_ORDER = {"edge_neural_tts": 0, "azure_speech": 1, "google_cloud_tts": 2}

# Explicit, script-accurate preferred Edge Neural TTS locales for catalogue BCP 47 codes.
# Fixes previous bugs where:
#   - zh-Hans / zh-Hant picked Cantonese (zh-HK) by alphabetical order
#   - en / fr / es / de / ar / nl / ur picked arbitrary first alphabetical accents (en-AU, fr-BE, es-AR, de-AT, ar-DZ, nl-BE, ur-IN)
#   - tl / no / yue failed to match fil-PH / nb-NO / zh-HK
#   - iu picked Latin script (iu-Latn-CA) instead of Canadian Syllabics (iu-Cans-CA)
_PREFERRED_TTS_LOCALE: dict[str, str] = {
    "en": "en-US",
    "fr": "fr-FR",
    "fr-ca": "fr-CA",
    "es": "es-ES",
    "de": "de-DE",
    "ar": "ar-SA",
    "nl": "nl-NL",
    "pt": "pt-BR",
    "pt-br": "pt-BR",
    "pt-pt": "pt-PT",
    "ur": "ur-PK",
    "bn": "bn-BD",
    "sw": "sw-KE",
    "ta": "ta-IN",
    "zh": "zh-CN",
    "zh-hans": "zh-CN",
    "zh-cn": "zh-CN",
    "zh-hant": "zh-TW",
    "zh-tw": "zh-TW",
    "yue": "zh-HK",
    "tl": "fil-PH",
    "fil": "fil-PH",
    "no": "nb-NO",
    "nb": "nb-NO",
    "he": "he-IL",
    "iw": "he-IL",
    "jv": "jv-ID",
    "jw": "jv-ID",
    "iu": "iu-Cans-CA",
    "am": "am-ET",
    "so": "so-SO",
    "fa": "fa-IR",
    "fa-af": "fa-IR",
    "sr": "sr-RS",
}

# Preferred natural native voice per locale when multiple voices exist
_PREFERRED_VOICE_NAME: dict[str, str] = {
    "en-US": "en-US-AvaNeural",
    "en-GB": "en-GB-SoniaNeural",
    "fr-FR": "fr-FR-YvetteNeural",
    "fr-CA": "fr-CA-SylvieNeural",
    "es-ES": "es-ES-ElviraNeural",
    "es-MX": "es-MX-DaliaNeural",
    "de-DE": "de-DE-TanjaNeural",
    "ar-SA": "ar-SA-ZariyahNeural",
    "ar-EG": "ar-EG-SalmaNeural",
    "nl-NL": "nl-NL-FennaNeural",
    "pt-BR": "pt-BR-FranciscaNeural",
    "pt-PT": "pt-PT-RaquelNeural",
    "ur-PK": "ur-PK-UzmaNeural",
    "bn-BD": "bn-BD-NabanitaNeural",
    "sw-KE": "sw-KE-ZuriNeural",
    "ta-IN": "ta-IN-PallaviNeural",
    "zh-CN": "zh-CN-XiaoxiaoNeural",
    "zh-TW": "zh-TW-HsiaoChenNeural",
    "zh-HK": "zh-HK-HiuGaaiNeural",
    "fil-PH": "fil-PH-BlessicaNeural",
    "nb-NO": "nb-NO-PernilleNeural",
    "he-IL": "he-IL-HilaNeural",
    "am-ET": "am-ET-MekdesNeural",
    "so-SO": "so-SO-UbaxNeural",
    "fa-IR": "fa-IR-DilaraNeural",
    "iu-Cans-CA": "iu-Cans-CA-SiqiniqNeural",
}

# Catalogue codes that MUST NOT fall back to a base-code voice because the script or language
# genuinely differs (e.g., Arabic-script Jawi Malay vs Latin Malay; Shahmukhi vs Gurmukhi Punjabi;
# Norwegian Nynorsk vs Bokmål).
_NO_BASE_FALLBACK_CODES: set[str] = {
    "ms-arab",
    "pa-arab",
    "nn",
}

# Honest dialect notes when a closely related, mutually intelligible voice is mapped
_DIALECT_NOTES: dict[str, str] = {
    "fa-af": "Using Persian (fa-IR) neural voice for Dari (fa-AF), as no dedicated Dari neural voice is available from the current provider catalogue.",
}

_MAX_TTS_CHUNK_CHARS = 1500
_MAX_TTS_TOTAL_CHARS = 4000


def _normalize_code(code: str) -> str:
    return (code or "").strip().lower().replace("_", "-")


def _filter_voices_for_language(voices: list[dict], language_code: str) -> tuple[list[dict], Optional[str], Optional[str]]:
    """Return (matching_voices, resolved_locale, dialect_note) strictly avoiding wrong-script or English fallbacks."""
    norm = _normalize_code(language_code)
    if not norm or norm == "auto":
        return [], None, None

    # 1. Exact locale match first (e.g. "fr-CA", "pt-BR", "ar-EG", "en-GB", "zh-CN")
    exact = [v for v in voices if _normalize_code(v["locale"]) == norm]
    if exact:
        locale = exact[0]["locale"]
        return _sort_locale_voices(exact, locale), locale, None

    # 2. Explicit script-safe preference map (handles zh-Hans->zh-CN, tl->fil-PH, no->nb-NO, en->en-US, etc.)
    preferred_locale = _PREFERRED_TTS_LOCALE.get(norm)
    if preferred_locale:
        pref_matches = [v for v in voices if _normalize_code(v["locale"]) == _normalize_code(preferred_locale)]
        if pref_matches:
            locale = pref_matches[0]["locale"]
            return _sort_locale_voices(pref_matches, locale), locale, _DIALECT_NOTES.get(norm)

    # 3. Refuse cross-script / distinct-language fallback (e.g. ms-Arab must NOT use Latin ms-MY)
    if norm in _NO_BASE_FALLBACK_CODES:
        return [], None, None

    # 4. Safe base-language match ONLY when catalogue code has no conflicting script subtag
    parts = norm.split("-")
    base = parts[0]
    if len(parts) > 1 and parts[1].lower() in ("arab", "cyrl", "latn", "hans", "hant", "deva", "cans", "mtei", "geor"):
        # Require exact match on base + script prefix when script subtag is specified
        prefix = f"{base}-{parts[1].lower()}"
        script_matches = [v for v in voices if _normalize_code(v["locale"]).startswith(prefix)]
        if script_matches:
            locale = script_matches[0]["locale"]
            same_locale = [v for v in script_matches if v["locale"] == locale]
            return _sort_locale_voices(same_locale, locale), locale, _DIALECT_NOTES.get(norm)
        return [], None, None

    base_matches = [
        v for v in voices if _normalize_code(v["locale"]).startswith(f"{base}-") or _normalize_code(v["locale"]) == base
    ]
    if not base_matches:
        return [], None, None

    # Group by locale so we pick one coherent locale rather than mixing accents
    by_locale: dict[str, list[dict]] = {}
    for v in base_matches:
        by_locale.setdefault(v["locale"], []).append(v)
    chosen_locale = sorted(by_locale.keys())[0]
    return _sort_locale_voices(by_locale[chosen_locale], chosen_locale), chosen_locale, _DIALECT_NOTES.get(norm)


def _sort_locale_voices(voices: list[dict], locale: str) -> list[dict]:
    preferred = _PREFERRED_VOICE_NAME.get(locale)

    def quality_rank(voice: dict) -> int:
        if voice.get("provider") != "google_cloud_tts":
            return 0
        name = voice["short_name"].lower()
        if "chirp3-hd" in name:
            return 0
        if "studio" in name:
            return 1
        if "neural2" in name:
            return 2
        if "wavenet" in name:
            return 3
        if "standard" in name:
            return 4
        return 2

    return sorted(
        voices,
        key=lambda v: (
            0 if preferred and v["short_name"] == preferred else 1,
            _TTS_PROVIDER_ORDER.get(v.get("provider", "edge_neural_tts"), 99),
            quality_rank(v),
            1 if "Multilingual" in v["short_name"] else 0,
            v["short_name"],
        ),
    )


def get_cached_tts_voices() -> list[dict]:
    """Return currently cached TTS voices without triggering network I/O."""
    return list(_VOICE_CACHE)


def is_language_tts_supported_cached(language_code: str) -> Optional[bool]:
    """Return cached support across configured native-voice providers."""
    voices = _VOICE_CACHE + _AZURE_VOICE_CACHE + _GOOGLE_VOICE_CACHE
    if not voices:
        return None
    matches, _, _ = _filter_voices_for_language(voices, language_code)
    return bool(matches)


def configured_tts_engines() -> list[str]:
    """Return server-side TTS providers that are enabled and have required credentials."""
    settings = get_settings()
    engines: list[str] = []
    if settings.edge_tts_enabled and find_spec("edge_tts") is not None:
        engines.append("edge_neural_tts")
    if settings.azure_speech_key and settings.azure_speech_region:
        engines.append("azure_speech")
    if settings.google_speech_api_key:
        engines.append("google_cloud_tts")
    return engines


async def _request_tts_provider(
    provider: str,
    method: str,
    url: str,
    **kwargs,
) -> httpx.Response:
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await send_with_backoff(
            client,
            method,
            url,
            provider=provider,
            attempts=2,
            **kwargs,
        )
    if response.status_code >= 400:
        raise ProviderUnavailableError(
            f"{provider} returned HTTP {response.status_code}. Check its credentials, region, and service availability.",
            details={"provider": provider, "status_code": response.status_code},
        )
    return response


async def _list_edge_voices(force_refresh: bool = False) -> list[dict]:
    global _VOICE_CACHE, _VOICE_CACHE_TS
    settings = get_settings()
    if not settings.edge_tts_enabled:
        return []
    cache_expired = (time.monotonic() - _VOICE_CACHE_TS) > _VOICE_CACHE_TTL_SECONDS
    if force_refresh or not _VOICE_CACHE or cache_expired:
        try:
            import edge_tts

            voices = await edge_tts.list_voices()
            _VOICE_CACHE = [
                {
                    "short_name": v["ShortName"],
                    "locale": v["Locale"],
                    "gender": v.get("Gender", ""),
                    "friendly_name": v.get("FriendlyName", v["ShortName"]),
                    "provider": "edge_neural_tts",
                }
                for v in voices
            ]
            _VOICE_CACHE_TS = time.monotonic()
        except Exception as exc:
            logger.warning("Failed to fetch edge-tts voice catalogue: %s", exc)
            if not _VOICE_CACHE:
                raise ProviderUnavailableError(
                    "Could not reach the Edge Neural TTS voice catalogue.",
                    code="TTS_CATALOGUE_UNAVAILABLE",
                    details={"provider": "edge_neural_tts"},
                ) from exc
    return list(_VOICE_CACHE)


async def _list_azure_voices(force_refresh: bool = False) -> list[dict]:
    global _AZURE_VOICE_CACHE, _AZURE_VOICE_CACHE_TS
    settings = get_settings()
    if not settings.azure_speech_key or not settings.azure_speech_region:
        return []
    region = settings.azure_speech_region.strip().lower()
    if not region or any(char not in "abcdefghijklmnopqrstuvwxyz0123456789-" for char in region):
        raise ProviderUnavailableError(
            "Azure Speech region is invalid.",
            code="TTS_PROVIDER_CONFIGURATION_INVALID",
            details={"provider": "azure_speech"},
        )
    cache_expired = (time.monotonic() - _AZURE_VOICE_CACHE_TS) > _VOICE_CACHE_TTL_SECONDS
    if force_refresh or not _AZURE_VOICE_CACHE or cache_expired:
        try:
            response = await _request_tts_provider(
                "Azure Speech",
                "GET",
                f"https://{region}.tts.speech.microsoft.com/cognitiveservices/voices/list",
                headers={"Ocp-Apim-Subscription-Key": settings.azure_speech_key},
            )
            raw_voices = response.json()
            _AZURE_VOICE_CACHE = [
                {
                    "short_name": item["ShortName"],
                    "locale": item["Locale"],
                    "gender": item.get("Gender", ""),
                    "friendly_name": item.get("LocalName", item["ShortName"]),
                    "provider": "azure_speech",
                }
                for item in raw_voices
                if "neural" in str(item.get("VoiceType", "")).lower()
                and item.get("ShortName")
                and item.get("Locale")
            ]
            _AZURE_VOICE_CACHE_TS = time.monotonic()
        except Exception as exc:
            logger.warning("Failed to fetch Azure Speech voice catalogue: %s", exc)
            if not _AZURE_VOICE_CACHE:
                raise ProviderUnavailableError(
                    "Could not reach the Azure Speech voice catalogue.",
                    code="TTS_CATALOGUE_UNAVAILABLE",
                    details={"provider": "azure_speech"},
                ) from exc
    return list(_AZURE_VOICE_CACHE)


async def _list_google_voices(force_refresh: bool = False) -> list[dict]:
    global _GOOGLE_VOICE_CACHE, _GOOGLE_VOICE_CACHE_TS
    settings = get_settings()
    if not settings.google_speech_api_key:
        return []
    cache_expired = (time.monotonic() - _GOOGLE_VOICE_CACHE_TS) > _VOICE_CACHE_TTL_SECONDS
    if force_refresh or not _GOOGLE_VOICE_CACHE or cache_expired:
        try:
            response = await _request_tts_provider(
                "Google Cloud TTS",
                "GET",
                "https://texttospeech.googleapis.com/v1/voices",
                headers={"X-Goog-Api-Key": settings.google_speech_api_key},
            )
            raw_voices = response.json().get("voices", [])
            _GOOGLE_VOICE_CACHE = [
                {
                    "short_name": item["name"],
                    "locale": locale,
                    "gender": item.get("ssmlGender", ""),
                    "friendly_name": item["name"],
                    "provider": "google_cloud_tts",
                }
                for item in raw_voices
                if item.get("name")
                for locale in item.get("languageCodes", [])
            ]
            _GOOGLE_VOICE_CACHE_TS = time.monotonic()
        except Exception as exc:
            logger.warning("Failed to fetch Google Cloud TTS voice catalogue: %s", exc)
            if not _GOOGLE_VOICE_CACHE:
                raise ProviderUnavailableError(
                    "Could not reach the Google Cloud TTS voice catalogue.",
                    code="TTS_CATALOGUE_UNAVAILABLE",
                    details={"provider": "google_cloud_tts"},
                ) from exc
    return list(_GOOGLE_VOICE_CACHE)


async def _load_tts_voices(force_refresh: bool = False) -> tuple[list[dict], list[str]]:
    voices: list[dict] = []
    errors: list[str] = []
    settings = get_settings()
    loaders = []
    if settings.edge_tts_enabled:
        loaders.append(("Edge Neural TTS", _list_edge_voices))
    if settings.azure_speech_key and settings.azure_speech_region:
        loaders.append(("Azure Speech", _list_azure_voices))
    if settings.google_speech_api_key:
        loaders.append(("Google Cloud TTS", _list_google_voices))
    for provider, loader in loaders:
        try:
            voices.extend(await loader(force_refresh))
        except AppError as exc:
            errors.append(f"{provider}: {exc.message}")
        except Exception as exc:
            logger.exception("Unexpected error loading %s voice catalogue", provider)
            errors.append(f"{provider}: catalogue unavailable")
    voices.sort(key=lambda item: _TTS_PROVIDER_ORDER.get(item.get("provider", ""), 99))
    return voices, errors


async def list_tts_voices(language_filter: Optional[str] = None, force_refresh: bool = False) -> list[dict]:
    """Return cached/native voices from every configured TTS provider."""
    voices, _ = await _load_tts_voices(force_refresh)
    if language_filter:
        matches, _, _ = _filter_voices_for_language(voices, language_filter)
        return matches
    return voices


async def get_tts_support(language_code: str) -> dict:
    """Report genuine native neural TTS availability across configured providers."""
    voices, catalogue_errors = await _load_tts_voices()
    if not configured_tts_engines():
        return {
            "supported": False,
            "language_code": language_code,
            "engine": None,
            "resolved_locale": None,
            "default_voice": None,
            "voices": [],
            "dialect_note": None,
            "reason": "No text-to-speech provider is configured on this server.",
        }
    if not voices and catalogue_errors:
        return {
            "supported": False,
            "language_code": language_code,
            "engine": None,
            "resolved_locale": None,
            "default_voice": None,
            "voices": [],
            "dialect_note": None,
            "reason": "Configured TTS voice catalogues are temporarily unavailable.",
        }
    matches, resolved_locale, dialect_note = _filter_voices_for_language(voices, language_code)
    if not matches:
        reason = (
            f"No configured provider currently offers a suitable native voice for '{language_code}'. "
            "Configure Azure Speech or Google Cloud TTS credentials for additional language coverage; "
            "AbayaAI will not substitute an unrelated language voice (including English)."
        )
        if catalogue_errors:
            reason += " One or more provider catalogues could not be checked."
        return {
            "supported": False,
            "language_code": language_code,
            "engine": None,
            "resolved_locale": None,
            "default_voice": None,
            "voices": [],
            "dialect_note": None,
            "reason": reason,
        }
    engine = matches[0].get("provider", "edge_neural_tts")
    return {
        "supported": True,
        "language_code": language_code,
        "engine": engine,
        "resolved_locale": resolved_locale,
        "default_voice": matches[0]["short_name"],
        "voices": matches,
        "dialect_note": dialect_note,
        "reason": None,
    }


async def pick_voice_for_language(language_code: str, preferred_voice: Optional[str] = None) -> tuple[str, Optional[str]]:
    """Select a genuinely matching voice across configured providers."""
    voices, catalogue_errors = await _load_tts_voices()
    if not configured_tts_engines():
        raise ProviderNotConfiguredError(
            "No text-to-speech provider is configured on this server."
        )
    if not voices and catalogue_errors:
        raise ProviderUnavailableError(
            "Configured TTS voice catalogues are temporarily unavailable. Please retry in a moment.",
            code="TTS_CATALOGUE_UNAVAILABLE",
            details={"catalogue_errors": catalogue_errors},
        )
    matches, resolved_locale, dialect_note = _filter_voices_for_language(voices, language_code)
    if not matches:
        if catalogue_errors:
            raise ProviderUnavailableError(
                "One or more configured TTS voice catalogues could not be checked. Please retry.",
                code="TTS_CATALOGUE_UNAVAILABLE",
                details={"catalogue_errors": catalogue_errors},
            )
        raise UnsupportedCapabilityError(
            f"Neural text-to-speech is not currently supported for '{language_code}'. "
            "No suitable native voice is available from configured providers, so no audio was generated "
            "to avoid unintelligible wrong-language pronunciation.",
            code="TTS_LANGUAGE_UNSUPPORTED",
            details={"language_code": language_code, "engines": configured_tts_engines()},
        )

    if preferred_voice:
        allowed_names = {v["short_name"] for v in matches}
        if preferred_voice not in allowed_names:
            raise UnsupportedCapabilityError(
                f"Voice '{preferred_voice}' does not match language '{language_code}' (resolved locale: {resolved_locale}).",
                code="TTS_VOICE_LANGUAGE_MISMATCH",
                details={
                    "language_code": language_code,
                    "requested_voice": preferred_voice,
                    "resolved_locale": resolved_locale,
                    "valid_voices": sorted(allowed_names),
                },
            )
        return preferred_voice, dialect_note

    return matches[0]["short_name"], dialect_note


def _is_valid_mp3_bytes(data: bytes) -> bool:
    if len(data) < 64:
        return False
    # ID3v2 header or MPEG audio frame sync (0xFF 0xE0+)
    return data[:3] == b"ID3" or (data[0] == 0xFF and (data[1] & 0xE0) == 0xE0)


async def _synthesize_provider_chunk(provider: str, text: str, voice: dict) -> bytes:
    provider_id = voice.get("provider", "edge_neural_tts")
    voice_name = voice["short_name"]
    if provider_id == "edge_neural_tts":
        import edge_tts

        communicate = edge_tts.Communicate(text, voice_name)
        buf = bytearray()
        async for item in communicate.stream():
            if item.get("type") == "audio":
                buf.extend(item.get("data", b""))
        audio = bytes(buf)
    elif provider_id == "azure_speech":
        settings = get_settings()
        locale = html.escape(voice["locale"], quote=True)
        safe_voice = html.escape(voice_name, quote=True)
        ssml_text = html.escape(text, quote=False)
        ssml = (
            '<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" '
            f'xml:lang="{locale}"><voice name="{safe_voice}">{ssml_text}</voice></speak>'
        )
        region = settings.azure_speech_region.strip().lower()
        response = await _request_tts_provider(
            "Azure Speech",
            "POST",
            f"https://{region}.tts.speech.microsoft.com/cognitiveservices/v1",
            headers={
                "Ocp-Apim-Subscription-Key": settings.azure_speech_key,
                "Content-Type": "application/ssml+xml",
                "X-Microsoft-OutputFormat": "audio-24khz-48kbitrate-mono-mp3",
                "User-Agent": "AbayaAI",
            },
            content=ssml.encode("utf-8"),
        )
        audio = response.content
    elif provider_id == "google_cloud_tts":
        settings = get_settings()
        response = await _request_tts_provider(
            "Google Cloud TTS",
            "POST",
            "https://texttospeech.googleapis.com/v1/text:synthesize",
            headers={
                "X-Goog-Api-Key": settings.google_speech_api_key,
                "Content-Type": "application/json",
            },
            json={
                "input": {"text": text},
                "voice": {"languageCode": voice["locale"], "name": voice_name},
                "audioConfig": {"audioEncoding": "MP3"},
            },
        )
        try:
            audio = base64.b64decode(response.json()["audioContent"], validate=True)
        except (KeyError, ValueError, TypeError) as exc:
            raise ProviderUnavailableError(
                "Google Cloud TTS returned an invalid audio response.",
                details={"provider": "google_cloud_tts"},
            ) from exc
    else:
        raise ProviderUnavailableError(
            "Selected TTS provider is not supported by this server.",
            details={"provider": provider_id},
        )

    if not _is_valid_mp3_bytes(audio):
        raise ProviderUnavailableError(
            f"{provider} returned invalid or empty MP3 audio for voice '{voice_name}'.",
            details={"provider": provider_id, "voice": voice_name},
        )
    return audio


async def synthesize_speech_to_file(
    db: Session,
    text: str,
    language_code: str,
    voice: Optional[str] = None,
) -> tuple[UploadedFile, Path, str]:
    """Generate MP3 audio using the first available compatible native voice/provider."""
    settings = get_settings()
    prepared = prepare_text_for_tts(text)
    if not prepared:
        raise ValidationAppError("Cannot synthesize empty text.", code="EMPTY_INPUT")
    if len(prepared) > _MAX_TTS_TOTAL_CHARS:
        raise ValidationAppError(
            f"Text exceeds the {_MAX_TTS_TOTAL_CHARS}-character speech synthesis limit. Shorten the text and retry.",
            code="TTS_TEXT_TOO_LONG",
        )
    if not configured_tts_engines():
        raise ProviderNotConfiguredError(
            "No text-to-speech provider is configured. Enable Edge TTS or configure Azure Speech / Google Cloud TTS."
        )

    catalogue, catalogue_errors = await _load_tts_voices()
    matches, _, _ = _filter_voices_for_language(catalogue, language_code)
    if not matches:
        if catalogue_errors:
            raise ProviderUnavailableError(
                "Configured TTS voice catalogues are temporarily unavailable. Please retry in a moment.",
                code="TTS_CATALOGUE_UNAVAILABLE",
                details={"catalogue_errors": catalogue_errors},
            )
        raise UnsupportedCapabilityError(
            f"No configured TTS provider offers a suitable native voice for '{language_code}'.",
            code="TTS_LANGUAGE_UNSUPPORTED",
            details={"language_code": language_code, "engines": configured_tts_engines()},
        )
    if voice:
        allowed = [item for item in matches if item["short_name"] == voice]
        if not allowed:
            _, resolved_locale, _ = _filter_voices_for_language(catalogue, language_code)
            raise UnsupportedCapabilityError(
                f"Voice '{voice}' does not match language '{language_code}' (resolved locale: {resolved_locale}).",
                code="TTS_VOICE_LANGUAGE_MISMATCH",
                details={
                    "language_code": language_code,
                    "requested_voice": voice,
                    "resolved_locale": resolved_locale,
                    "valid_voices": sorted({item["short_name"] for item in matches}),
                },
            )
        matches = allowed

    chunks = [c for _, c in split_preserving_separators(prepared, max_len=_MAX_TTS_CHUNK_CHARS) if c.strip()]
    audio_data: Optional[bytes] = None
    selected_voice: Optional[str] = None
    synthesis_errors: list[str] = []
    for candidate in matches:
        try:
            parts = [
                await _synthesize_provider_chunk(candidate.get("provider", "edge_neural_tts"), chunk, candidate)
                for chunk in chunks
            ]
            audio_data = b"".join(parts)
            selected_voice = candidate["short_name"]
            break
        except AppError as exc:
            synthesis_errors.append(f"{candidate.get('provider', 'TTS')}: {exc.message}")
            logger.warning("TTS synthesis failed using %s: %s", candidate.get("provider"), exc.message)
            if voice:
                break
        except Exception as exc:
            provider_name = candidate.get("provider", "TTS")
            synthesis_errors.append(f"{provider_name}: synthesis failed")
            logger.exception("Unexpected TTS synthesis failure using %s", provider_name)
            if voice:
                break

    if audio_data is None or selected_voice is None:
        raise ProviderUnavailableError(
            "Speech synthesis failed for all compatible configured providers. "
            + "; ".join(synthesis_errors),
            details={"language_code": language_code, "providers_tried": [m.get("provider") for m in matches]},
        )

    out_path = settings.upload_path / f"{uuid.uuid4().hex}.mp3"
    out_path.write_bytes(audio_data)
    expires_at = datetime.now(timezone.utc) + timedelta(hours=settings.upload_expiry_hours)
    rec = UploadedFile(
        original_filename=f"translation_{language_code}.mp3",
        stored_filename=out_path.name,
        content_type="audio/mpeg",
        file_size_bytes=out_path.stat().st_size,
        file_purpose="output",
        expires_at=expires_at,
    )
    db.add(rec)
    db.commit()
    return rec, out_path, selected_voice


async def _transcribe_openai_whisper(audio_path: Path, language_code: Optional[str]) -> tuple[str, Optional[str]]:
    settings = get_settings()
    headers = {"Authorization": f"Bearer {settings.openai_audio_api_key}"}
    data: dict[str, str] = {"model": "whisper-1", "response_format": "verbose_json"}
    if language_code and language_code != "auto":
        data["language"] = language_code.split("-")[0]
    async with httpx.AsyncClient(timeout=45.0) as client:
        with audio_path.open("rb") as f:
            resp = await client.post(
                "https://api.openai.com/v1/audio/transcriptions",
                headers=headers,
                data=data,
                files={"file": (audio_path.name, f, "application/octet-stream")},
            )
    if resp.status_code != 200:
        raise ProviderUnavailableError(f"OpenAI Whisper transcription failed (HTTP {resp.status_code}).")
    body = resp.json()
    return (body.get("text") or "").strip(), body.get("language")


def _transcribe_speech_recognition(audio_path: Path, language_code: Optional[str]) -> tuple[str, Optional[str]]:
    """Use SpeechRecognition library for PCM WAV / FLAC / AIFF files (no paid API key required)."""
    import speech_recognition as sr

    ext = audio_path.suffix.lower()
    if ext not in (".wav", ".flac", ".aiff", ".aif"):
        raise ValidationAppError(
            f"Direct server transcription for '{ext}' requires OPENAI_AUDIO_API_KEY (Whisper) or uploading a WAV/FLAC file. "
            "You can also use the live microphone recorder in the Audio tab for instant browser transcription.",
            code="AUDIO_FORMAT_NEEDS_CLOUD_STT",
        )
    recognizer = sr.Recognizer()
    with sr.AudioFile(str(audio_path)) as source:
        audio_data = recognizer.record(source)
    lang = "en-US" if not language_code or language_code == "auto" else language_code
    try:
        transcript = recognizer.recognize_google(audio_data, language=lang)
        return transcript.strip(), lang.split("-")[0]
    except sr.UnknownValueError:
        raise ValidationAppError(
            "Speech could not be clearly recognized in this audio file.",
            code="STT_UNRECOGNIZED",
        )
    except sr.RequestError as exc:
        raise ProviderUnavailableError(f"Speech recognition service error: {exc}")


async def transcribe_audio_file(
    audio_path: Path, language_code: Optional[str] = "auto"
) -> tuple[str, Optional[str], str]:
    """Transcribe audio file using configured cloud STT or SpeechRecognition WAV/FLAC fallback."""
    settings = get_settings()
    if settings.openai_audio_api_key:
        text, detected = await _transcribe_openai_whisper(audio_path, language_code)
        return text, detected, "openai_whisper"

    try:
        import speech_recognition  # noqa: F401
    except ImportError:
        raise ProviderNotConfiguredError(
            "No speech-to-text engine is configured on this server. Set OPENAI_AUDIO_API_KEY or install SpeechRecognition."
        )

    text, detected = _transcribe_speech_recognition(audio_path, language_code)
    return text, detected, "google_web_speech"


async def process_audio_translation(
    db: Session,
    upload: UploadFile,
    source_language: str,
    target_language: str,
) -> dict:
    """Full audio pipeline: upload -> STT -> shared translation engine -> neural TTS MP3."""
    in_file, in_path = save_upload_record(
        db, upload, "audio", ALLOWED_AUDIO_EXTENSIONS, ALLOWED_AUDIO_MIMES
    )
    transcript, detected_stt_lang, stt_engine = await transcribe_audio_file(in_path, source_language)

    warnings: list[str] = []
    if stt_engine == "google_web_speech" and (not source_language or source_language == "auto"):
        warnings.append(
            "Automatic speech language detection is unavailable without OPENAI_AUDIO_API_KEY (Whisper); "
            "the server speech recognizer assumed English (en-US). Select the exact source language if the speaker used another language."
        )

    effective_source = source_language if source_language != "auto" else (detected_stt_lang or "auto")
    out = await provider_router.route_translate(
        db=db,
        text=transcript,
        target_language=target_language,
        source_language=effective_source,
        feature="text",
    )

    audio_url: Optional[str] = None
    tts_voice: Optional[str] = None
    dialect_note = _DIALECT_NOTES.get(_normalize_code(target_language))
    if dialect_note:
        warnings.append(dialect_note)
    try:
        mp3_rec, _, selected_voice = await synthesize_speech_to_file(
            db, out.translated_text, target_language
        )
        audio_url = f"/api/v1/speech/audio/{mp3_rec.id}"
        tts_voice = selected_voice
    except AppError as exc:
        warnings.append(f"Translated audio generation unavailable: {exc.message}")

    return {
        "filename": in_file.original_filename,
        "original_audio_url": f"/api/v1/speech/audio/{in_file.id}",
        "stt_engine": stt_engine,
        "detected_source_language": out.detected_source_language or detected_stt_lang,
        "transcript": transcript,
        "target_language": target_language,
        "translated_text": out.translated_text,
        "provider": out.provider_slug,
        "quality_notice": out.quality_notice,
        "translated_audio_url": audio_url,
        "tts_voice": tts_voice,
        "warnings": warnings,
    }


def get_audio_file(db: Session, file_id: str) -> tuple[UploadedFile, Path]:
    settings = get_settings()
    rec = db.get(UploadedFile, file_id)
    if not rec or rec.deleted_at is not None:
        raise NotFoundError("Audio file not found or expired.")
    path = (settings.upload_path / rec.stored_filename).resolve()
    if settings.upload_path not in path.parents or not path.exists():
        raise NotFoundError("Audio file is missing from storage.")
    return rec, path
