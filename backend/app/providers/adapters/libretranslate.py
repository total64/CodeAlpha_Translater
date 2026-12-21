from __future__ import annotations

import time
from typing import Optional

import httpx

from app.core.config import get_settings
from app.core.exceptions import ProviderUnavailableError, UnsupportedCapabilityError
from app.providers.base import (
    BaseTranslationProvider,
    DetectionOutput,
    LanguageSupportInfo,
    ProviderHealthResult,
    TranslationOutput,
)
from app.providers.http_utils import send_with_backoff

# LibreTranslate uses 'zt' for Traditional Chinese and 'zh-Hans' / 'zh' for Simplified
_LT_CODE_MAP = {
    "zh-hans": "zh-Hans",
    "zh-hant": "zh-Hant",
    "zh-cn": "zh-Hans",
    "zh-tw": "zt",
    "pt-br": "pt-BR",
    "pt-pt": "pt",
    "no": "nb",
}


class LibreTranslateAdapter(BaseTranslationProvider):
    slug = "libretranslate"
    name = "LibreTranslate (Self-Hosted)"
    supported_features = ["text", "detect"]

    def __init__(self) -> None:
        self.settings = get_settings()

    def is_configured(self) -> bool:
        return bool(self.settings.libretranslate_enabled and self.settings.libretranslate_url)

    def _to_provider_code(self, code: str) -> str:
        norm = code.strip().replace("_", "-")
        return _LT_CODE_MAP.get(norm.lower(), norm)

    async def translate(
        self,
        text: str,
        target_language: str,
        source_language: Optional[str] = None,
    ) -> TranslationOutput:
        base = self.settings.libretranslate_url.rstrip("/")
        payload: dict = {
            "q": text,
            "source": (
                self._to_provider_code(source_language)
                if source_language and source_language != "auto"
                else "auto"
            ),
            "target": self._to_provider_code(target_language),
            "format": "text",
        }
        if self.settings.libretranslate_api_key:
            payload["api_key"] = self.settings.libretranslate_api_key
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await send_with_backoff(
                client,
                "POST",
                f"{base}/translate",
                provider=self.name,
                json=payload,
            )
        if resp.status_code == 400:
            raise UnsupportedCapabilityError(
                f"LibreTranslate does not support '{source_language}' to '{target_language}'.",
                code="UNSUPPORTED_LANGUAGE_PAIR",
                details={"provider": self.slug, "source_language": source_language, "target_language": target_language},
            )
        if resp.status_code != 200:
            raise ProviderUnavailableError(
                f"LibreTranslate returned HTTP {resp.status_code}.",
                details={"status_code": resp.status_code, "provider": self.slug},
            )
        try:
            body = resp.json()
        except ValueError as exc:
            raise ProviderUnavailableError(
                "LibreTranslate returned an unreadable response.",
                details={"provider": self.slug, "failure_kind": "invalid_response"},
            ) from exc
        detected = body.get("detectedLanguage") or {}
        explicit_src = source_language if source_language and source_language.lower() != "auto" else None
        return TranslationOutput(
            translated_text=body.get("translatedText", ""),
            provider_slug=self.slug,
            detected_source_language=detected.get("language") or explicit_src,
            detected_confidence=detected.get("confidence"),
        )

    async def detect(self, text: str) -> DetectionOutput:
        base = self.settings.libretranslate_url.rstrip("/")
        payload: dict = {"q": text}
        if self.settings.libretranslate_api_key:
            payload["api_key"] = self.settings.libretranslate_api_key
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await send_with_backoff(
                client,
                "POST",
                f"{base}/detect",
                provider=self.name,
                json=payload,
            )
        if resp.status_code != 200:
            raise ProviderUnavailableError(
                f"LibreTranslate detection failed (HTTP {resp.status_code}).",
                details={"status_code": resp.status_code, "provider": self.slug},
            )
        try:
            items = resp.json()
            top = items[0]
            language_code = top["language"]
        except (ValueError, IndexError, KeyError, TypeError) as exc:
            raise ProviderUnavailableError(
                "LibreTranslate returned no valid language detections.",
                details={"provider": self.slug, "failure_kind": "invalid_response"},
            ) from exc
        return DetectionOutput(
            language_code=language_code,
            confidence=top.get("confidence"),
            provider_slug=self.slug,
        )

    async def list_supported_languages(self) -> list[LanguageSupportInfo]:
        base = self.settings.libretranslate_url.rstrip("/")
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(f"{base}/languages")
        if resp.status_code != 200:
            raise ProviderUnavailableError("Failed to fetch LibreTranslate languages.")
        return [
            LanguageSupportInfo(
                code=it["code"],
                provider_code=it["code"],
                name=it.get("name", it["code"]),
                features=["text", "detect"],
            )
            for it in resp.json()
        ]

    async def health_check(self) -> ProviderHealthResult:
        if not self.is_configured():
            return ProviderHealthResult(healthy=False, status="unconfigured", message="LibreTranslate URL not enabled.")
        start = time.monotonic()
        try:
            langs = await self.list_supported_languages()
            ms = int((time.monotonic() - start) * 1000)
            return ProviderHealthResult(healthy=bool(langs), status="healthy" if langs else "degraded", latency_ms=ms, message=f"{len(langs)} languages installed.")
        except Exception as exc:
            return ProviderHealthResult(healthy=False, status="offline", message=str(exc))
