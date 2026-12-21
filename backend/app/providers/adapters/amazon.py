from __future__ import annotations

import asyncio
from typing import Optional

from app.core.config import get_settings
from app.core.exceptions import ProviderUnavailableError, UnsupportedCapabilityError
from app.providers.base import BaseTranslationProvider, ProviderHealthResult, TranslationOutput

_AWS_CODE_MAP = {
    "zh-hans": "zh",
    "zh-hant": "zh-TW",
    "zh-cn": "zh",
    "zh-tw": "zh-TW",
    "nb": "no",
    "iw": "he",
    "jw": "jv",
}


class AmazonTranslateAdapter(BaseTranslationProvider):
    slug = "amazon"
    name = "Amazon Translate"
    supported_features = ["text", "document"]
    detection_uses_translation_endpoint = True

    def __init__(self) -> None:
        self.settings = get_settings()

    def is_configured(self) -> bool:
        return bool(
            self.settings.amazon_translate_enabled
            and self.settings.aws_access_key_id
            and self.settings.aws_secret_access_key
        )

    def _to_provider_code(self, code: str) -> str:
        norm = code.strip().replace("_", "-")
        return _AWS_CODE_MAP.get(norm.lower(), norm)

    async def translate(
        self,
        text: str,
        target_language: str,
        source_language: Optional[str] = None,
    ) -> TranslationOutput:
        try:
            import boto3  # type: ignore
        except ImportError:
            raise ProviderUnavailableError(
                "boto3 is required for Amazon Translate. Install boto3 and configure AWS credentials."
            )

        src_code = (
            self._to_provider_code(source_language)
            if source_language and source_language != "auto"
            else "auto"
        )
        tgt_code = self._to_provider_code(target_language)

        def _call() -> dict:
            client = boto3.client(
                "translate",
                region_name=self.settings.aws_region,
                aws_access_key_id=self.settings.aws_access_key_id,
                aws_secret_access_key=self.settings.aws_secret_access_key,
            )
            return client.translate_text(
                Text=text,
                SourceLanguageCode=src_code,
                TargetLanguageCode=tgt_code,
            )

        try:
            resp = await asyncio.to_thread(_call)
        except Exception as exc:
            error_code = ""
            response = getattr(exc, "response", None)
            if isinstance(response, dict):
                error_code = str((response.get("Error") or {}).get("Code") or "")
            if error_code == "UnsupportedLanguagePairException":
                raise UnsupportedCapabilityError(
                    f"Amazon Translate does not support '{source_language}' to '{target_language}'.",
                    code="UNSUPPORTED_LANGUAGE_PAIR",
                    details={"provider": self.slug, "source_language": source_language, "target_language": target_language},
                ) from exc
            if error_code in {"ThrottlingException", "TooManyRequestsException", "LimitExceededException"}:
                raise ProviderUnavailableError(
                    "Amazon Translate is temporarily rate-limited. Wait a moment and try again.",
                    code="PROVIDER_RATE_LIMITED",
                    details={"provider": self.slug, "failure_kind": "rate_limit", "aws_code": error_code},
                ) from exc
            if "Timeout" in type(exc).__name__ or "EndpointConnection" in type(exc).__name__:
                raise ProviderUnavailableError(
                    "Amazon Translate could not be reached. Wait a moment and try again.",
                    details={"provider": self.slug, "failure_kind": "outage"},
                ) from exc
            if error_code:
                raise ProviderUnavailableError(
                    f"Amazon Translate returned {error_code}.",
                    details={"provider": self.slug, "aws_code": error_code},
                ) from exc
            raise
        return TranslationOutput(
            translated_text=resp.get("TranslatedText", ""),
            provider_slug=self.slug,
            detected_source_language=resp.get("SourceLanguageCode"),
        )

    async def health_check(self) -> ProviderHealthResult:
        if not self.is_configured():
            return ProviderHealthResult(healthy=False, status="unconfigured", message="AWS credentials not configured.")
        return ProviderHealthResult(healthy=True, status="healthy", message="AWS credentials configured.")
