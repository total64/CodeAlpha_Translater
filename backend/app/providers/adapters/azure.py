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

# Map AbayaAI BCP 47 catalogue codes to Azure AI Translator language codes
_AZURE_CODE_MAP = {
    "zh-hans": "zh-Hans",
    "zh-hant": "zh-Hant",
    "zh-cn": "zh-Hans",
    "zh-tw": "zh-Hant",
    "tl": "fil",
    "no": "nb",
    "iw": "he",
    "jw": "jv",
    "fa-af": "prs",
    "fr-ca": "fr-ca",
    "pt-br": "pt",
    "pt-pt": "pt-pt",
}
_AZURE_REVERSE_MAP = {
    "prs": "fa-AF",
    "fr-ca": "fr-CA",
    "pt-pt": "pt-PT",
}


class AzureTranslatorAdapter(BaseTranslationProvider):
    slug = "azure"
    name = "Microsoft Azure AI Translator"
    supported_features = ["text", "detect", "document"]

    def __init__(self) -> None:
        self.settings = get_settings()

    def is_configured(self) -> bool:
        return bool(self.settings.azure_translator_enabled and self.settings.azure_translator_key)

    def _to_provider_code(self, code: str) -> str:
        norm = code.strip().replace("_", "-")
        return _AZURE_CODE_MAP.get(norm.lower(), norm)

    def _from_provider_code(self, code: str) -> str:
        norm = code.strip().replace("_", "-")
        return _AZURE_REVERSE_MAP.get(norm.lower(), norm)

    def _headers(self) -> dict[str, str]:
        return {
            "Ocp-Apim-Subscription-Key": self.settings.azure_translator_key,
            "Ocp-Apim-Subscription-Region": self.settings.azure_translator_region,
            "Content-Type": "application/json",
        }

    def _raise_azure_error(
        self,
        resp: httpx.Response,
        *,
        source_language: Optional[str] = None,
        target_language: Optional[str] = None,
    ) -> None:
        err_code = 0
        err_msg = ""
        try:
            err_obj = resp.json().get("error") or {}
            err_code = err_obj.get("code") or 0
            err_msg = str(err_obj.get("message") or "")
        except ValueError:
            pass
        if resp.status_code in (401, 403):
            raise ProviderUnavailableError(
                f"Azure AI Translator authentication failed (HTTP {resp.status_code}). Check your API key and region.",
                code="PROVIDER_AUTH_FAILED",
                details={"status_code": resp.status_code, "provider": self.slug, "failure_kind": "authentication"},
            )
        if resp.status_code == 400 and (
            err_code in (400035, 400036)
            or "language" in err_msg.lower()
            and any(w in err_msg.lower() for w in ("not valid", "unsupported", "not supported"))
        ):
            raise UnsupportedCapabilityError(
                f"Azure AI Translator does not support '{source_language}' to '{target_language}'.",
                code="UNSUPPORTED_LANGUAGE_PAIR",
                details={"provider": self.slug, "source_language": source_language, "target_language": target_language},
            )
        raise ProviderUnavailableError(
            f"Azure AI Translator returned HTTP {resp.status_code}.",
            details={"status_code": resp.status_code, "provider": self.slug},
        )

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
        endpoint = self.settings.azure_translator_endpoint.rstrip("/")
        params: dict[str, str] = {"api-version": "3.0", "to": self._to_provider_code(target_language)}
        if source_language and source_language != "auto":
            params["from"] = self._to_provider_code(source_language)
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await send_with_backoff(
                client,
                "POST",
                f"{endpoint}/translate",
                provider=self.name,
                params=params,
                headers=self._headers(),
                json=[{"text": t} for t in texts],
            )
        if resp.status_code != 200:
            self._raise_azure_error(resp, source_language=source_language, target_language=target_language)
        try:
            body = resp.json()
        except ValueError as exc:
            raise ProviderUnavailableError(
                "Azure AI Translator returned an unreadable response.",
                details={"provider": self.slug, "failure_kind": "invalid_response"},
            ) from exc
        if not isinstance(body, list) or len(body) != len(texts):
            raise ProviderUnavailableError("Azure AI Translator returned an incomplete batch response.")
        results: list[TranslationOutput] = []
        for item in body:
            translations = item.get("translations") or []
            if not translations or "text" not in translations[0]:
                raise ProviderUnavailableError("Azure AI Translator returned an empty segment.")
            detected_info = item.get("detectedLanguage") or {}
            det_code = detected_info.get("language")
            results.append(
                TranslationOutput(
                    translated_text=translations[0]["text"],
                    provider_slug=self.slug,
                    detected_source_language=(
                        self._from_provider_code(det_code)
                        if det_code
                        else (source_language if source_language and source_language != "auto" else None)
                    ),
                    detected_confidence=detected_info.get("score"),
                )
            )
        return results

    async def detect(self, text: str) -> DetectionOutput:
        endpoint = self.settings.azure_translator_endpoint.rstrip("/")
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await send_with_backoff(
                client,
                "POST",
                f"{endpoint}/detect",
                provider=self.name,
                params={"api-version": "3.0"},
                headers=self._headers(),
                json=[{"text": text}],
            )
        if resp.status_code != 200:
            self._raise_azure_error(resp)
        try:
            items = resp.json()
            top = items[0]
            language_code = top["language"]
        except (ValueError, IndexError, KeyError, TypeError) as exc:
            raise ProviderUnavailableError(
                "Azure language detection returned an invalid response.",
                details={"provider": self.slug, "failure_kind": "invalid_response"},
            ) from exc
        return DetectionOutput(
            language_code=self._from_provider_code(language_code),
            confidence=top.get("score"),
            provider_slug=self.slug,
        )

    async def list_supported_languages(self) -> list[LanguageSupportInfo]:
        endpoint = self.settings.azure_translator_endpoint.rstrip("/")
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(f"{endpoint}/languages", params={"api-version": "3.0", "scope": "translation"})
        if resp.status_code != 200:
            raise ProviderUnavailableError("Failed to fetch Azure supported languages.")
        translation_map = resp.json().get("translation", {})
        return [
            LanguageSupportInfo(code=code, provider_code=code, name=meta.get("name", code), features=["text", "detect", "document"])
            for code, meta in translation_map.items()
        ]

    async def health_check(self) -> ProviderHealthResult:
        if not self.is_configured():
            return ProviderHealthResult(healthy=False, status="unconfigured", message="Credentials not configured.")
        start = time.monotonic()
        try:
            langs = await self.list_supported_languages()
            ms = int((time.monotonic() - start) * 1000)
            return ProviderHealthResult(healthy=bool(langs), status="healthy" if langs else "degraded", latency_ms=ms, message=f"{len(langs)} languages available.")
        except Exception as exc:
            return ProviderHealthResult(healthy=False, status="offline", message=str(exc))
