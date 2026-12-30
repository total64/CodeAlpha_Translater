from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core.exceptions import ProviderUnavailableError, ValidationAppError
from app.providers.base import DetectionOutput, TranslationOutput
from app.services.local_language_detection import detect_language_locally
from app.services.ocr_service import OcrExtraction, OcrRegion
from app.services.provider_health import provider_health
from app.services.provider_router import ProviderRouter
from app.utils.text_processing import normalize_source_text


@pytest.fixture(autouse=True)
def reset_provider_health():
    provider_health.reset()
    yield
    provider_health.reset()


@pytest.mark.asyncio
async def test_detection_falls_back_to_local_after_provider_rate_limit(monkeypatch):
    router = ProviderRouter()
    adapter = SimpleNamespace(
        detect=AsyncMock(
            side_effect=ProviderUnavailableError("Live endpoint rate-limited the request.")
        )
    )
    monkeypatch.setattr(
        router,
        "_ordered_enabled_adapters",
        lambda db, feature: [(SimpleNamespace(slug="google_web"), adapter)],
    )

    result = await router.route_detect(None, "This is a clear English sentence for detection.")

    assert result.language_code == "en"
    assert result.provider_slug == "local"
    assert result.confidence is not None


@pytest.mark.asyncio
async def test_detection_works_locally_without_configured_remote_provider(monkeypatch):
    router = ProviderRouter()
    monkeypatch.setattr(router, "_ordered_enabled_adapters", lambda db, feature: [])

    result = await router.route_detect(None, "Bonjour, comment allez-vous aujourd'hui?")

    assert result.language_code == "fr"
    assert result.provider_slug == "local"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("text", "expected_code"),
    [
        ("This is an English sentence for translation.", "en"),
        ("Akkam jirta? Afaan Oromoo dubbachuun natti tola.", "om"),
        ("Bonjour, comment allez-vous aujourd'hui?", "fr"),
        ("Hola, buenos días. ¿Cómo estás?", "es"),
    ],
)
async def test_detection_uses_local_fallback_for_supported_languages(
    monkeypatch, text: str, expected_code: str
):
    router = ProviderRouter()
    public_translate_adapter = SimpleNamespace(
        detection_uses_translation_endpoint=True,
        detect=AsyncMock(side_effect=NotImplementedError),
    )
    monkeypatch.setattr(
        router,
        "_ordered_enabled_adapters",
        lambda db, feature: [(SimpleNamespace(slug="google_web"), public_translate_adapter)],
    )

    result = await router.route_detect(None, text)

    assert result.language_code == expected_code
    assert result.provider_slug == "local"
    public_translate_adapter.detect.assert_not_awaited()


@pytest.mark.asyncio
async def test_invalid_provider_detection_code_uses_local_fallback(monkeypatch):
    router = ProviderRouter()
    detector = SimpleNamespace(
        detect=AsyncMock(return_value=DetectionOutput("und", 0.99, "test_provider"))
    )
    monkeypatch.setattr(
        router,
        "_ordered_enabled_adapters",
        lambda db, feature: [(SimpleNamespace(slug="test_provider"), detector)],
    )

    result = await router.route_detect(None, "Bonjour, comment allez-vous aujourd'hui?")

    assert result.language_code == "fr"
    assert result.provider_slug == "local"


@pytest.mark.asyncio
async def test_uncertain_detection_requests_manual_source_without_none(monkeypatch):
    router = ProviderRouter()
    public_translate_adapter = SimpleNamespace(detection_uses_translation_endpoint=True)
    monkeypatch.setattr(
        router,
        "_ordered_enabled_adapters",
        lambda db, feature: [(SimpleNamespace(slug="google_web"), public_translate_adapter)],
    )

    with pytest.raises(ValidationAppError) as exc_info:
        await router.route_detect(None, "qwx zpt")

    assert exc_info.value.code == "LANGUAGE_DETECTION_UNCERTAIN"
    assert "select it manually" in exc_info.value.message.lower()
    assert "None" not in exc_info.value.message


@pytest.mark.asyncio
async def test_temporary_detection_failure_has_clear_manual_source_error(monkeypatch):
    router = ProviderRouter()
    detector = SimpleNamespace(
        detect=AsyncMock(
            side_effect=ProviderUnavailableError(
                "Detection endpoint returned HTTP 429."
            )
        )
    )
    monkeypatch.setattr(
        router,
        "_ordered_enabled_adapters",
        lambda db, feature: [(SimpleNamespace(slug="cloud_detector"), detector)],
    )

    with pytest.raises(ProviderUnavailableError) as exc_info:
        await router.route_detect(None, "qwx zpt")

    assert "HTTP 429" in exc_info.value.message
    assert "select the source language manually" in exc_info.value.message.lower()
    assert "None" not in exc_info.value.message


def test_local_detection_recognizes_non_latin_scripts_and_rejects_ambiguous_text():
    japanese = detect_language_locally("これは日本語の文章です。")
    ambiguous = detect_language_locally("xyz qwerty")

    assert japanese is not None
    assert japanese.language_code == "ja"
    assert ambiguous is None


@pytest.mark.parametrize(
    ("lines", "expected_code"),
    [
        (
            [
                "Across coastal wetlands, seasonal migration patterns",
                "reveal changes in regional biodiversity.",
                "Researchers compare these observations each year.",
            ],
            "en",
        ),
        (
            [
                "Las comunidades rurales conservan tradiciones culturales",
                "transmitidas entre generaciones durante siglos.",
            ],
            "es",
        ),
        (
            [
                "Akkam jirta? Afaan Oromoo",
                "dubbachuun natti tola baay'ee.",
            ],
            "om",
        ),
    ],
)
def test_ocr_extracted_multiline_text_detects_language(lines: list[str], expected_code: str):
    extraction = OcrExtraction(
        engine="rapidocr",
        regions=[OcrRegion(text=line, bbox=[0, index * 20, 200, index * 20 + 15]) for index, line in enumerate(lines)],
    )
    cleaned = normalize_source_text(extraction.full_text, unwrap_lines=True, fix_ocr_spacing=True)

    result = detect_language_locally(cleaned)

    assert len(cleaned.split()) >= 8
    assert result is not None
    assert result.language_code == expected_code
    assert result.confidence is not None


def test_ocr_text_with_insufficient_language_evidence_remains_uncertain():
    extraction = OcrExtraction(
        engine="rapidocr",
        regions=[
            OcrRegion(text="Qwx zpt blorf", bbox=[0, 0, 200, 15]),
            OcrRegion(text="Tren vash qump", bbox=[0, 20, 200, 35]),
        ],
    )
    cleaned = normalize_source_text(extraction.full_text, unwrap_lines=True, fix_ocr_spacing=True)

    assert detect_language_locally(cleaned) is None


@pytest.mark.asyncio
async def test_auto_source_is_resolved_before_explicit_source_fallback(monkeypatch):
    router = ProviderRouter()
    capability_db = SimpleNamespace(
        scalar=lambda _statement: None,
        add=lambda _capability: None,
        flush=lambda: None,
    )
    primary = SimpleNamespace(
        slug="google_web",
        requires_explicit_source=False,
        translate=AsyncMock(side_effect=ProviderUnavailableError("temporarily rate-limited")),
    )
    fallback = SimpleNamespace(
        slug="mymemory",
        requires_explicit_source=True,
        translate=AsyncMock(
            return_value=TranslationOutput(
                translated_text="Bonjour le monde",
                provider_slug="mymemory",
            )
        ),
    )
    monkeypatch.setattr(
        router,
        "_ordered_enabled_adapters",
        lambda db, feature, preferred_slug=None: [
            (SimpleNamespace(id="google", slug="google_web"), primary),
            (SimpleNamespace(id="mymemory", slug="mymemory"), fallback),
        ],
    )
    monkeypatch.setattr(router, "_supports_direction", lambda *args: True)
    monkeypatch.setattr(
        router,
        "route_detect",
        AsyncMock(return_value=DetectionOutput("om", 0.99, "local")),
    )

    result = await router.route_translate(
        capability_db,
        "Akkam jirta?",
        target_language="fr",
        source_language="auto",
    )

    assert result.provider_slug == "mymemory"
    assert fallback.translate.await_args.kwargs["source_language"] == "om"


@pytest.mark.asyncio
async def test_manual_source_language_bypasses_detection(monkeypatch):
    router = ProviderRouter()
    capability_db = SimpleNamespace(
        scalar=lambda _statement: None,
        add=lambda _capability: None,
        flush=lambda: None,
    )
    fallback = SimpleNamespace(
        slug="mymemory",
        requires_explicit_source=True,
        translate=AsyncMock(
            return_value=TranslationOutput(
                translated_text="Hello",
                provider_slug="mymemory",
                detected_source_language="om",
            )
        ),
    )
    monkeypatch.setattr(
        router,
        "_ordered_enabled_adapters",
        lambda db, feature, preferred_slug=None: [
            (SimpleNamespace(id="mymemory", slug="mymemory"), fallback)
        ],
    )
    monkeypatch.setattr(router, "_supports_direction", lambda *args: True)
    detect = AsyncMock(side_effect=AssertionError("manual source must not trigger detection"))
    monkeypatch.setattr(router, "route_detect", detect)

    result = await router.route_translate(
        capability_db,
        "Akkam jirta?",
        target_language="en",
        source_language="om",
    )

    assert result.detected_source_language == "om"
    assert fallback.translate.await_args.kwargs["source_language"] == "om"
    detect.assert_not_awaited()


@pytest.mark.asyncio
async def test_auto_source_is_resolved_before_explicit_source_batch_fallback(monkeypatch):
    router = ProviderRouter()
    capability_db = SimpleNamespace(
        scalar=lambda _statement: None,
        add=lambda _capability: None,
        flush=lambda: None,
    )
    primary = SimpleNamespace(
        slug="google_web",
        requires_explicit_source=False,
        translate_batch=AsyncMock(side_effect=ProviderUnavailableError("temporarily rate-limited")),
    )
    fallback = SimpleNamespace(
        slug="mymemory",
        requires_explicit_source=True,
        translate_batch=AsyncMock(
            return_value=[
                TranslationOutput(
                    translated_text="Bonjour le monde",
                    provider_slug="mymemory",
                )
            ]
        ),
    )
    monkeypatch.setattr(
        router,
        "_ordered_enabled_adapters",
        lambda db, feature, preferred_slug=None: [
            (SimpleNamespace(id="google", slug="google_web"), primary),
            (SimpleNamespace(id="mymemory", slug="mymemory"), fallback),
        ],
    )
    monkeypatch.setattr(router, "_supports_direction", lambda *args: True)
    monkeypatch.setattr(
        router,
        "route_detect",
        AsyncMock(return_value=DetectionOutput("en", 0.99, "local")),
    )

    result = await router.route_translate_batch(
        capability_db,
        ["Hello world"],
        target_language="fr",
        source_language="auto",
    )

    assert result[0].provider_slug == "mymemory"
    assert fallback.translate_batch.await_args.kwargs["source_language"] == "en"
