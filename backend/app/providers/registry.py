from __future__ import annotations

from typing import Optional

from app.providers.adapters.amazon import AmazonTranslateAdapter
from app.providers.adapters.azure import AzureTranslatorAdapter
from app.providers.adapters.deepl import DeepLAdapter
from app.providers.adapters.google_cloud import GoogleCloudTranslateAdapter
from app.providers.adapters.google_web import GoogleWebTranslateAdapter
from app.providers.adapters.libretranslate import LibreTranslateAdapter
from app.providers.adapters.mymemory import MyMemoryAdapter
from app.providers.base import BaseTranslationProvider


class ProviderRegistry:
    """Central registry of all translation provider adapters."""

    def __init__(self) -> None:
        self._adapters: dict[str, BaseTranslationProvider] = {}
        self.register(GoogleCloudTranslateAdapter())
        self.register(AzureTranslatorAdapter())
        self.register(DeepLAdapter())
        self.register(AmazonTranslateAdapter())
        self.register(LibreTranslateAdapter())
        self.register(GoogleWebTranslateAdapter())
        self.register(MyMemoryAdapter())

    def register(self, adapter: BaseTranslationProvider) -> None:
        self._adapters[adapter.slug] = adapter

    def get(self, slug: str) -> Optional[BaseTranslationProvider]:
        return self._adapters.get(slug)

    def all(self) -> list[BaseTranslationProvider]:
        return list(self._adapters.values())

    def configured(self) -> list[BaseTranslationProvider]:
        return [a for a in self._adapters.values() if a.is_configured()]


provider_registry = ProviderRegistry()
