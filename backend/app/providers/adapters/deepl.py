from __future__ import annotations

import time
from typing import Optional

import httpx

from app.core.config import get_settings
from app.core.exceptions import ProviderUnavailableError, UnsupportedCapabilityError
from app.providers.base import (
    BaseTranslationProvider,
    LanguageSupportInfo,
    ProviderHealthResult,
    TranslationOutput,
)
from app.providers.http_utils import send_with_backoff

# DeepL requires specific regional target codes for EN, PT, and ZH variants
_DEEPL_TARGET_MAP = {
    "en": "EN-US",
    "en-us": "EN-US",
    "en-gb": "EN-GB",
    "pt": "PT-BR",
    "pt-br": "PT-BR",
    "pt-pt": "PT-PT",
    "zh": "ZH-HANS",
    "zh-hans": "ZH-HANS",
    "zh-cn": "ZH-HANS",
    "zh-hant": "ZH-HANT",
    "zh-tw": "ZH-HANT",
    "no": "NB",
    "nb": "NB",
}
_DEEPL_SOURCE_MAP = {
    "zh-hans": "ZH",
    "zh-hant": "ZH",
    "zh-cn": "ZH",
    "zh-tw": "ZH",
    "no": "NB",
}


class DeepLAdapter(BaseTranslationProvider):
    slug = "deepl"
    name = "DeepL API"
    supported_features = ["text", "document"]
    detection_uses_translation_endpoint = True

    def __init__(self) -> None:
        self.settings = get_settings()

    def is_configured(self) -> bool:
        return bool(self.settings.deepl_enabled and self.settings.deepl_api_key)

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"DeepL-Auth-Key {self.settings.deepl_api_key}"}

    def _to_target_code(self, code: str) -> str:
        norm = code.strip().replace("_", "-").lower()
        return _DEEPL_TARGET_MAP.get(norm, norm.upper())

    def _to_source_code(self, code: str) -> str:
        norm = code.strip().replace("_", "-").lower()
        return _DEEPL_SOURCE_MAP.get(norm, norm.split("-")[0].upper())

    async def translate(
        self,
        text: str,
        target_language: str,
        source_language: Optional[str] = None,
    ) -> TranslationOutput:
        outputs = await self.translate_batch([text], target_language, source_language)
        return outputs[0]

    async def translate_batch(
        self,
        texts: list[str],
        target_language: str,
        source_language: Optional[str] = None,
    ) -> list[TranslationOutput]:
        if not texts:
            return []
        base = self.settings.deepl_api_url.rstrip("/")
        payload: dict = {"text": texts, "target_lang": self._to_target_code(target_language)}
        if source_language and source_language != "auto":
            payload["source_lang"] = self._to_source_code(source_language)
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await send_with_backoff(
                client,
                "POST",
                f"{base}/v2/translate",
                provider=self.name,
                headers=self._headers(),
                json=payload,
            )
        if resp.status_code == 456:
            raise ProviderUnavailableError(
                "DeepL API character quota has been exceeded.",
                code="PROVIDER_RATE_LIMITED",
                details={"status_code": 456, "provider": self.slug, "failure_kind": "rate_limit"},
            )
        if resp.status_code == 403:
            raise ProviderUnavailableError(
                "DeepL API authentication failed. Check DEEPL_API_KEY and DEEPL_API_URL.",
                code="PROVIDER_AUTH_FAILED",
                details={"status_code": 403, "provider": self.slug, "failure_kind": "authentication"},
            )
        if resp.status_code == 400:
            raise UnsupportedCapabilityError(
                f"DeepL API does not support '{source_language}' to '{target_language}'.",
                code="UNSUPPORTED_LANGUAGE_PAIR",
                details={"provider": self.slug, "source_language": source_language, "target_language": target_language},
            )
        if resp.status_code != 200:
            raise ProviderUnavailableError(
                f"DeepL API returned HTTP {resp.status_code}.",
                details={"status_code": resp.status_code, "provider": self.slug},
            )
        try:
            translations = resp.json().get("translations", [])
        except ValueError as exc:
            raise ProviderUnavailableError(
                "DeepL API returned an unreadable response.",
                details={"provider": self.slug, "failure_kind": "invalid_response"},
            ) from exc
        if len(translations) != len(texts):
            raise ProviderUnavailableError("DeepL returned an incomplete batch translation.")
        explicit_src = source_language if source_language and source_language.lower() != "auto" else None
        return [
            TranslationOutput(
                translated_text=item.get("text", ""),
                provider_slug=self.slug,
                detected_source_language=(
                    item.get("detected_source_language", "").lower() or explicit_src
                ),
            )
            for item in translations
        ]

    async def list_supported_languages(self) -> list[LanguageSupportInfo]:
        base = self.settings.deepl_api_url.rstrip("/")
        async with httpx.AsyncClient(timeout=15.0) as client:
            src_resp = await client.get(f"{base}/v2/languages", headers=self._headers(), params={"type": "source"})
            tgt_resp = await client.get(f"{base}/v2/languages", headers=self._headers(), params={"type": "target"})
        if src_resp.status_code != 200 or tgt_resp.status_code != 200:
            raise ProviderUnavailableError("Failed to fetch DeepL languages.")
        src_codes = {it["language"].lower(): it["name"] for it in src_resp.json()}
        tgt_codes = {it["language"].lower(): it["name"] for it in tgt_resp.json()}
        all_codes = sorted(set(src_codes) | set(tgt_codes))
        return [
            LanguageSupportInfo(
                code=c,
                provider_code=c.upper(),
                name=tgt_codes.get(c) or src_codes.get(c, c),
                supports_source=c in src_codes,
                supports_target=c in tgt_codes,
                features=["text", "document"],
            )
            for c in all_codes
        ]

    async def health_check(self) -> ProviderHealthResult:
        if not self.is_configured():
            return ProviderHealthResult(healthy=False, status="unconfigured", message="Credentials not configured.")
        start = time.monotonic()
        try:
            base = self.settings.deepl_api_url.rstrip("/")
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(f"{base}/v2/usage", headers=self._headers())
            ms = int((time.monotonic() - start) * 1000)
            if resp.status_code == 200:
                return ProviderHealthResult(healthy=True, status="healthy", latency_ms=ms, message="DeepL API reachable.")
            return ProviderHealthResult(healthy=False, status="degraded", latency_ms=ms, message=f"HTTP {resp.status_code}")
        except Exception as exc:
            return ProviderHealthResult(healthy=False, status="offline", message=str(exc))
