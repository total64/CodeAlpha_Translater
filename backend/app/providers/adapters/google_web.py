from __future__ import annotations

import asyncio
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
from app.services.language_codes import is_plausible_language_code
from app.utils.text_processing import split_preserving_separators

# Normalize select BCP 47 variants for Google Translate endpoint compatibility.
# Verified live: pa-Arab, ms-Arab, pt-BR, fr-CA, fa-AF, nb, and kmr are natively
# supported by the endpoint and MUST NOT be stripped to base codes (stripping
# pa-Arab->pa returned Gurmukhi instead of Shahmukhi; ms-Arab->ms returned Latin
# instead of Jawi!).
_CODE_MAP = {
    "zh-hans": "zh-CN",
    "zh-hant": "zh-TW",
    # Standard Moroccan Tamazight (Tifinagh): Google uses 'ber' (returns Tifinagh script)
    "zgh": "ber",
}
_REVERSE_MAP = {
    "zh-cn": "zh-Hans",
    "zh-tw": "zh-Hant",
    "iw": "he",
    "jw": "jv",
    "ber": "zgh",
}

# Verified unsupported language codes on Google Translate's public endpoint
# (endpoint returns HTTP 400). Reject honestly with 422 instead of 502.
_UNSUPPORTED_CODES = {"nah", "nqo", "nn", "syr"}


class GoogleWebTranslateAdapter(BaseTranslationProvider):
    """Real live translation adapter using Google Translate's public HTTPS endpoint.

    Uses POST form encoding (safe for long and non-Latin UTF-8 inputs), separator-preserving
    sentence/paragraph chunking, bounded retries for transient errors, and sentinel-free
    concurrent batching so segments never corrupt or echo across boundaries.
    """

    slug = "google_web"
    name = "Google Translate (Live Web Engine)"
    supported_features = ["text", "detect"]
    # Standalone detection must not spend the public translation quota.
    detection_uses_translation_endpoint = True

    _ENDPOINT = "https://translate.googleapis.com/translate_a/single"
    _HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; AbayaAI/2.0)"}

    def __init__(self) -> None:
        self.settings = get_settings()

    def is_configured(self) -> bool:
        return bool(self.settings.google_web_translate_enabled)

    def _to_provider_code(self, code: str) -> str:
        norm = code.strip().replace("_", "-")
        return _CODE_MAP.get(norm.lower(), norm)

    def _from_provider_code(self, code: str) -> str:
        norm = code.strip().replace("_", "-")
        return _REVERSE_MAP.get(norm.lower(), norm)

    async def _translate_chunk(
        self, client: httpx.AsyncClient, text: str, source_code: str, target_code: str
    ) -> tuple[str, Optional[str], Optional[float]]:
        params = {
            "client": "gtx",
            "sl": source_code,
            "tl": target_code,
            "dt": "t",
        }
        resp = await send_with_backoff(
            client,
            "POST",
            self._ENDPOINT,
            provider=self.name,
            params=params,
            data={"q": text},
        )
        if resp.status_code == 302:
            raise ProviderUnavailableError(
                "Live translation endpoint temporarily rate-limited this request. Wait a moment and try again, "
                "or configure a dedicated API key (Google Cloud, Azure, or DeepL).",
                code="PROVIDER_RATE_LIMITED",
                details={"status_code": 302, "provider": self.slug, "failure_kind": "rate_limit"},
            )
        if resp.status_code != 200:
            if resp.status_code == 400:
                raise UnsupportedCapabilityError(
                    f"Language direction '{source_code}' -> '{target_code}' is not supported by the live translation engine.",
                    code="UNSUPPORTED_LANGUAGE_PAIR",
                    details={"provider": self.slug, "source_language": source_code, "target_language": target_code},
                )
            raise ProviderUnavailableError(
                f"Live translation endpoint returned HTTP {resp.status_code}.",
                details={"status_code": resp.status_code, "provider": self.slug},
            )

        try:
            data = resp.json()
        except ValueError as exc:
            raise ProviderUnavailableError(
                "Live translation endpoint returned an unreadable response.",
                details={"provider": self.slug, "failure_kind": "invalid_response"},
            ) from exc
        segments = data[0] if isinstance(data, list) and data else None
        if not segments or not isinstance(segments, list):
            raise ProviderUnavailableError(
                "Translation service returned an empty result.",
                details={"provider": self.slug, "failure_kind": "invalid_response"},
            )

        translated = "".join(
            seg[0]
            for seg in segments
            if isinstance(seg, list) and seg and isinstance(seg[0], str)
        )
        raw_detected = data[2] if len(data) > 2 and isinstance(data[2], str) else None
        detected = raw_detected if raw_detected and is_plausible_language_code(raw_detected) else None
        confidence = data[6] if len(data) > 6 and isinstance(data[6], (int, float)) else None
        return translated, detected, float(confidence) if confidence is not None else None

    async def _translate_with_client(
        self,
        client: httpx.AsyncClient,
        text: str,
        target_language: str,
        source_language: Optional[str] = None,
    ) -> TranslationOutput:
        if target_language.strip().lower() in _UNSUPPORTED_CODES:
            raise UnsupportedCapabilityError(
                f"Target language '{target_language}' is not currently supported by the live Google web translation engine. "
                "Configure a commercial provider (Google Cloud Translation v3 or Azure AI Translator) if available for this language.",
                code="UNSUPPORTED_LANGUAGE_PAIR",
                details={"provider": self.slug, "target_language": target_language},
            )
        if source_language and source_language.strip().lower() in _UNSUPPORTED_CODES:
            raise UnsupportedCapabilityError(
                f"Source language '{source_language}' is not currently supported by the live Google web translation engine. "
                "Configure a commercial provider (Google Cloud Translation v3 or Azure AI Translator) if available for this language.",
                code="UNSUPPORTED_LANGUAGE_PAIR",
                details={"provider": self.slug, "source_language": source_language},
            )

        sl = "auto" if not source_language or source_language == "auto" else self._to_provider_code(source_language)
        tl = self._to_provider_code(target_language)

        if not text.strip():
            return TranslationOutput(
                translated_text=text,
                provider_slug=self.slug,
                detected_source_language=source_language if source_language != "auto" else None,
            )

        if sl != "auto" and sl.lower() == tl.lower():
            return TranslationOutput(
                translated_text=text,
                provider_slug=self.slug,
                detected_source_language=self._from_provider_code(sl),
                detected_confidence=1.0,
            )

        pieces = split_preserving_separators(text, max_len=1800)
        assembled: list[str] = []
        detected_lang: Optional[str] = None
        detected_conf: Optional[float] = None

        for sep, chunk in pieces:
            part, det, conf = await self._translate_chunk(client, chunk, sl, tl)
            assembled.append(f"{sep}{part}")
            if detected_lang is None and det:
                detected_lang = self._from_provider_code(det)
            if detected_conf is None and conf is not None:
                detected_conf = round(conf, 3)

        explicit_src = source_language if source_language and source_language.lower() != "auto" else None
        return TranslationOutput(
            translated_text="".join(assembled),
            provider_slug=self.slug,
            detected_source_language=detected_lang or explicit_src,
            detected_confidence=detected_conf,
            quality_notice="Translated via live public Google Translate endpoint. For enterprise SLA/DPA, configure commercial API keys in .env.",
        )

    async def translate(
        self,
        text: str,
        target_language: str,
        source_language: Optional[str] = None,
    ) -> TranslationOutput:
        async with httpx.AsyncClient(timeout=25.0, headers=self._HEADERS) as client:
            return await self._translate_with_client(client, text, target_language, source_language)

    async def translate_batch(
        self,
        texts: list[str],
        target_language: str,
        source_language: Optional[str] = None,
    ) -> list[TranslationOutput]:
        """Translate each segment independently via a shared connection pool (no sentinel tokens)."""
        if not texts:
            return []
        sem = asyncio.Semaphore(4)
        async with httpx.AsyncClient(timeout=25.0, headers=self._HEADERS) as client:
            async def _one(t: str) -> TranslationOutput:
                async with sem:
                    return await self._translate_with_client(client, t, target_language, source_language)

            return list(await asyncio.gather(*(_one(t) for t in texts)))

    async def detect(self, text: str) -> DetectionOutput:
        raise NotImplementedError(
            "Language detection does not call the public Google translation endpoint."
        )

    async def list_supported_languages(self) -> list[LanguageSupportInfo]:
        return []

    async def health_check(self) -> ProviderHealthResult:
        if not self.is_configured():
            return ProviderHealthResult(healthy=False, status="unconfigured", message="Disabled in configuration.")
        start = time.monotonic()
        try:
            res = await self.translate("hello", "es", "en")
            ms = int((time.monotonic() - start) * 1000)
            return ProviderHealthResult(
                healthy=bool(res.translated_text),
                status="healthy",
                latency_ms=ms,
                message="Live web engine reachable.",
            )
        except Exception as exc:
            return ProviderHealthResult(healthy=False, status="offline", message=str(exc))
