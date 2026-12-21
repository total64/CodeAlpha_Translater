from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class TranslationOutput:
    translated_text: str
    provider_slug: str
    detected_source_language: Optional[str] = None
    detected_confidence: Optional[float] = None
    quality_notice: Optional[str] = None
    raw_metadata: dict = field(default_factory=dict)


@dataclass
class DetectionOutput:
    language_code: str
    confidence: Optional[float]
    provider_slug: str


@dataclass
class LanguageSupportInfo:
    code: str
    provider_code: str
    name: str
    supports_source: bool = True
    supports_target: bool = True
    features: list[str] = field(default_factory=lambda: ["text"])


@dataclass
class ProviderHealthResult:
    healthy: bool
    status: str  # healthy | degraded | offline | unconfigured
    latency_ms: Optional[int] = None
    message: Optional[str] = None


class BaseTranslationProvider(ABC):
    """Common backend contract for every translation provider adapter."""

    slug: str
    name: str
    supported_features: list[str] = ["text"]
    requires_explicit_source: bool = False

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True when required credentials/URLs are present in environment."""

    @abstractmethod
    async def translate(
        self,
        text: str,
        target_language: str,
        source_language: Optional[str] = None,
    ) -> TranslationOutput:
        """Translate text from source_language (or auto if None) to target_language."""

    async def translate_batch(
        self,
        texts: list[str],
        target_language: str,
        source_language: Optional[str] = None,
    ) -> list[TranslationOutput]:
        """Translate a list of texts independently with guaranteed 1:1 alignment (no sentinel markers)."""
        if not texts:
            return []
        sem = asyncio.Semaphore(4)

        async def _one(t: str) -> TranslationOutput:
            async with sem:
                return await self.translate(
                    text=t,
                    target_language=target_language,
                    source_language=source_language,
                )

        return list(await asyncio.gather(*(_one(t) for t in texts)))

    async def detect(self, text: str) -> DetectionOutput:
        raise NotImplementedError(f"Provider '{self.slug}' does not support standalone detection.")

    async def list_supported_languages(self) -> list[LanguageSupportInfo]:
        return []

    async def health_check(self) -> ProviderHealthResult:
        if not self.is_configured():
            return ProviderHealthResult(healthy=False, status="unconfigured", message="Credentials not configured.")
        return ProviderHealthResult(healthy=True, status="healthy", message="Configured.")
