from __future__ import annotations

import asyncio
import threading
import time
from typing import Optional
from urllib.parse import quote

import httpx
from google.auth.exceptions import GoogleAuthError, TransportError as GoogleAuthTransportError
from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2 import service_account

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

_GOOGLE_CODE_MAP = {
    "zh-Hans": "zh-CN",
    "zh-Hant": "zh-TW",
    "pt-BR": "pt",
    "fr-CA": "fr",
}
_REVERSE_MAP = {"zh-CN": "zh-Hans", "zh-TW": "zh-Hant", "iw": "he"}
_CLOUD_TRANSLATION_SCOPE = "https://www.googleapis.com/auth/cloud-translation"
_RATE_LIMIT_REASONS = {"rateLimitExceeded", "userRateLimitExceeded"}
_AUTH_TIMEOUT_SECONDS = 20.0


class _TimedGoogleAuthRequest(GoogleAuthRequest):
    def __call__(
        self,
        url,
        method="GET",
        body=None,
        headers=None,
        timeout=_AUTH_TIMEOUT_SECONDS,
        **kwargs,
    ):
        bounded_timeout = (
            _AUTH_TIMEOUT_SECONDS
            if timeout is None
            else min(float(timeout), _AUTH_TIMEOUT_SECONDS)
        )
        return super().__call__(
            url,
            method=method,
            body=body,
            headers=headers,
            timeout=bounded_timeout,
            **kwargs,
        )


class GoogleCloudTranslateAdapter(BaseTranslationProvider):
    slug = "google_cloud"
    name = "Google Cloud Translation"
    supported_features = ["text", "detect", "document"]

    def __init__(self) -> None:
        self.settings = get_settings()
        self._credentials: Optional[service_account.Credentials] = None
        self._credentials_lock = threading.Lock()

    @property
    def _uses_service_account(self) -> bool:
        return bool(self.settings.google_cloud_project_id and self.settings.google_application_credentials)

    def is_configured(self) -> bool:
        return bool(
            self.settings.google_cloud_translate_enabled
            and (self.settings.google_translate_api_key or self._uses_service_account)
        )

    def _to_provider_code(self, code: str, *, v3: bool = False) -> str:
        return code if v3 else _GOOGLE_CODE_MAP.get(code, code)

    def _from_provider_code(self, code: str) -> str:
        return _REVERSE_MAP.get(code, code)

    def _service_account_token(self) -> str:
        try:
            with self._credentials_lock:
                if self._credentials is None:
                    self._credentials = service_account.Credentials.from_service_account_file(
                        self.settings.google_application_credentials,
                        scopes=[_CLOUD_TRANSLATION_SCOPE],
                    )
                if not self._credentials.valid:
                    self._credentials.refresh(_TimedGoogleAuthRequest())
                if not self._credentials.token:
                    raise ProviderUnavailableError(
                        "Google Cloud service-account authentication returned no access token.",
                        code="PROVIDER_AUTH_FAILED",
                        details={"provider": self.slug},
                    )
                return self._credentials.token
        except GoogleAuthTransportError as exc:
            raise ProviderUnavailableError(
                "Google Cloud authentication could not reach the token service.",
                code="PROVIDER_AUTH_FAILED",
                details={"provider": self.slug, "failure_kind": "outage"},
            ) from exc
        except (GoogleAuthError, OSError, ValueError) as exc:
            raise ProviderUnavailableError(
                "Google Cloud service-account authentication failed. Check the credential file and project settings.",
                code="PROVIDER_AUTH_FAILED",
                details={"provider": self.slug, "failure_kind": "authentication"},
            ) from exc

    async def _service_account_headers(self) -> dict[str, str]:
        token = await asyncio.to_thread(self._service_account_token)
        return {"Authorization": f"Bearer {token}"}

    def _v3_parent_url(self) -> str:
        project = quote(self.settings.google_cloud_project_id, safe="")
        location = quote(self.settings.google_cloud_location, safe="")
        return f"https://translation.googleapis.com/v3/projects/{project}/locations/{location}"

    def _v3_url(self, action: str) -> str:
        return f"{self._v3_parent_url()}:{action}"

    @staticmethod
    def _error_body(response: httpx.Response) -> tuple[str, str, set[str]]:
        try:
            error = response.json().get("error") or {}
        except ValueError:
            error = {}
        message = str(error.get("message") or "")
        status = str(error.get("status") or "")
        reasons = {
            str(item.get("reason") or "")
            for item in (error.get("errors") or [])
            if isinstance(item, dict)
        }
        return message, status, reasons

    def _raise_cloud_error(
        self,
        response: httpx.Response,
        *,
        source_language: Optional[str] = None,
        target_language: Optional[str] = None,
    ) -> None:
        message, status, reasons = self._error_body(response)
        if status == "RESOURCE_EXHAUSTED" or reasons.intersection(_RATE_LIMIT_REASONS):
            raise ProviderUnavailableError(
                "Google Cloud Translation is temporarily rate-limited. Retry after its quota window or use another configured provider.",
                code="PROVIDER_RATE_LIMITED",
                details={
                    "provider": self.slug,
                    "status_code": response.status_code,
                    "failure_kind": "rate_limit",
                },
            )

        unsupported = (
            response.status_code == 400
            and (
                "unsupportedlanguage" in " ".join(reasons).casefold()
                or "language code" in message.casefold()
                and any(term in message.casefold() for term in ("unsupported", "not supported", "invalid"))
            )
        )
        if unsupported:
            raise UnsupportedCapabilityError(
                f"Google Cloud Translation does not support '{source_language}' to '{target_language}'.",
                code="UNSUPPORTED_LANGUAGE_PAIR",
                details={
                    "provider": self.slug,
                    "source_language": source_language,
                    "target_language": target_language,
                },
            )
        raise ProviderUnavailableError(
            f"Google Cloud Translation returned HTTP {response.status_code}.",
            details={"status_code": response.status_code, "provider": self.slug},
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

        v3 = self._uses_service_account
        target_code = self._to_provider_code(target_language, v3=v3)
        source_code = (
            self._to_provider_code(source_language, v3=v3)
            if source_language and source_language != "auto"
            else None
        )
        if v3:
            url = self._v3_url("translateText")
            headers = await self._service_account_headers()
            payload: dict[str, object] = {
                "contents": texts,
                "targetLanguageCode": target_code,
                "mimeType": "text/plain",
            }
            if source_code:
                payload["sourceLanguageCode"] = source_code
            request_args = {"headers": headers, "json": payload}
        elif self.settings.google_translate_api_key:
            url = "https://translation.googleapis.com/language/translate/v2"
            payload = {"q": texts, "target": target_code, "format": "text"}
            if source_code:
                payload["source"] = source_code
            request_args = {
                "params": {"key": self.settings.google_translate_api_key},
                "json": payload,
            }
        else:
            raise ProviderUnavailableError(
                "Google Cloud Translation requires an API key or a project with service-account credentials.",
                code="PROVIDER_NOT_CONFIGURED",
                details={"provider": self.slug},
            )

        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await send_with_backoff(
                client,
                "POST",
                url,
                provider=self.name,
                **request_args,
            )
        if response.status_code != 200:
            self._raise_cloud_error(
                response,
                source_language=source_language,
                target_language=target_language,
            )

        try:
            body = response.json()
        except ValueError as exc:
            raise ProviderUnavailableError(
                "Google Cloud Translation returned an unreadable response.",
                details={"provider": self.slug, "failure_kind": "invalid_response"},
            ) from exc
        translations = (
            body.get("translations", [])
            if v3
            else body.get("data", {}).get("translations", [])
        )
        if len(translations) != len(texts):
            raise ProviderUnavailableError(
                "Google Cloud Translation returned an incomplete batch response.",
                details={"provider": self.slug, "failure_kind": "invalid_response"},
            )
        results: list[TranslationOutput] = []
        for item in translations:
            detected = item.get("detectedLanguageCode") or item.get("detectedSourceLanguage")
            results.append(
                TranslationOutput(
                    translated_text=item.get("translatedText", ""),
                    provider_slug=self.slug,
                    detected_source_language=(
                        self._from_provider_code(detected) if detected else source_language
                    ),
                )
            )
        return results

    async def detect(self, text: str) -> DetectionOutput:
        v3 = self._uses_service_account
        if v3:
            url = self._v3_url("detectLanguage")
            request_args = {
                "headers": await self._service_account_headers(),
                "json": {"content": text},
            }
        elif self.settings.google_translate_api_key:
            url = "https://translation.googleapis.com/language/translate/v2/detect"
            request_args = {
                "params": {"key": self.settings.google_translate_api_key},
                "json": {"q": text},
            }
        else:
            raise ProviderUnavailableError(
                "Google Cloud language detection requires an API key or service-account credentials.",
                code="PROVIDER_NOT_CONFIGURED",
                details={"provider": self.slug},
            )

        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await send_with_backoff(
                client,
                "POST",
                url,
                provider=self.name,
                **request_args,
            )
        if response.status_code != 200:
            self._raise_cloud_error(response)
        body = response.json()
        if v3:
            detections = body.get("languages") or []
            if not detections:
                raise ProviderUnavailableError("Google language detection returned no results.")
            top = detections[0]
            language_code = top.get("languageCode")
            confidence = top.get("confidence")
        else:
            detections = body.get("data", {}).get("detections", [[]])[0]
            if not detections:
                raise ProviderUnavailableError("Google language detection returned no results.")
            top = detections[0]
            language_code = top.get("language")
            confidence = top.get("confidence")
        if not language_code:
            raise ProviderUnavailableError("Google language detection returned an invalid result.")
        return DetectionOutput(
            language_code=self._from_provider_code(language_code),
            confidence=confidence,
            provider_slug=self.slug,
        )

    async def list_supported_languages(self) -> list[LanguageSupportInfo]:
        v3 = self._uses_service_account
        if v3:
            url = f"{self._v3_parent_url()}/supportedLanguages?displayLanguageCode=en"
            request_args = {"headers": await self._service_account_headers()}
        elif self.settings.google_translate_api_key:
            url = "https://translation.googleapis.com/language/translate/v2/languages"
            request_args = {
                "params": {"key": self.settings.google_translate_api_key, "target": "en"}
            }
        else:
            return []

        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await send_with_backoff(
                client,
                "GET",
                url,
                provider=self.name,
                **request_args,
            )
        if response.status_code != 200:
            self._raise_cloud_error(response)
        body = response.json()
        items = (
            body.get("supportedLanguages", [])
            if v3
            else body.get("data", {}).get("languages", [])
        )
        results: list[LanguageSupportInfo] = []
        for item in items:
            provider_code = item.get("languageCode") if v3 else item.get("language")
            if not provider_code:
                continue
            results.append(
                LanguageSupportInfo(
                    code=self._from_provider_code(provider_code),
                    provider_code=provider_code,
                    name=item.get("displayName") or item.get("name") or provider_code,
                    features=["text", "detect", "document"],
                )
            )
        return results

    async def health_check(self) -> ProviderHealthResult:
        if not self.is_configured():
            return ProviderHealthResult(healthy=False, status="unconfigured", message="Credentials not configured.")
        start = time.monotonic()
        try:
            languages = await self.list_supported_languages()
            ms = int((time.monotonic() - start) * 1000)
            return ProviderHealthResult(
                healthy=bool(languages),
                status="healthy" if languages else "degraded",
                latency_ms=ms,
                message=f"{len(languages)} languages discovered.",
            )
        except Exception as exc:
            return ProviderHealthResult(healthy=False, status="offline", message=str(exc))
