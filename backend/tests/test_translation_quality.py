from __future__ import annotations

import os
import tempfile
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

_tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
_tmp.close()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp.name}"
os.environ["GOOGLE_WEB_TRANSLATE_ENABLED"] = "true"

from app.core.exceptions import ProviderUnavailableError, UnsupportedCapabilityError  # noqa: E402
from app.core.rate_limit import rate_limiter  # noqa: E402
from app.database.connection import SessionLocal  # noqa: E402
from app.database.models import LanguageDirectionCapability, TranslationProvider  # noqa: E402
from app.main import app  # noqa: E402
from app.providers.adapters.google_cloud import GoogleCloudTranslateAdapter  # noqa: E402
from app.providers.adapters.mymemory import MyMemoryAdapter  # noqa: E402
from app.providers.base import TranslationOutput  # noqa: E402
from app.providers.registry import provider_registry  # noqa: E402
from app.services.ocr_service import OcrRegion, _group_ocr_regions_into_paragraphs  # noqa: E402
from app.services.provider_health import provider_health  # noqa: E402
from app.services.provider_router import provider_router  # noqa: E402
from app.utils.text_processing import (  # noqa: E402
    clean_translated_text,
    normalize_source_text,
    split_preserving_separators,
)

CAT_DOG_SOURCE = "The little cat is sleeping under the table. The dog is playing outside."
CAT_DOG_BAD_TRANSLATION = "Sareen xiqqoo sun minjaala jala ciiftee jirti. Sareen ala taphachaa jirti."


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(autouse=True)
def _reset(request: pytest.FixtureRequest):
    request.getfixturevalue("client")
    rate_limiter.reset()
    provider_health.reset()
    db = SessionLocal()
    try:
        db.query(LanguageDirectionCapability).delete()
        for slug in ("google_web", "mymemory"):
            p = db.query(TranslationProvider).filter_by(slug=slug).first()
            if p:
                p.is_enabled = True
                p.is_configured = True
        db.commit()
    finally:
        db.close()
    yield
    provider_health.reset()


# ---------------------------------------------------------------------------
# 1. Language-agnostic preprocessing & output cleanup unit tests
# ---------------------------------------------------------------------------

def test_normalize_fixes_ocr_spacing_and_wraps_without_breaking_identifiers():
    raw = (
        "YourPersonalityTraitScores\n"
        "This Big Five assessment measures your\n"
        "scores on five major dimensions of\n"
        "personality:Openness,\n"
        "Conscientiousness,Extraversion,\n"
        "Agreeableness,andNeuroticism\n"
        "(sometimesabbreviatedOCEAN)"
    )
    cleaned = normalize_source_text(raw)
    assert "Your Personality Trait Scores" in cleaned
    assert "personality: Openness," in cleaned
    assert "Conscientiousness, Extraversion," in cleaned
    assert "sometimesabbreviated OCEAN" in cleaned or "abbreviated OCEAN" in cleaned
    # Heading stays separate from body; body lines merge cleanly across wraps
    parts = cleaned.split("\n")
    assert parts[0] == "Your Personality Trait Scores"
    assert "measures your scores on five major dimensions" in parts[1]
    assert "personality: Openness, Conscientiousness, Extraversion," in parts[1]


def test_normalize_preserves_urls_emails_numbers_and_two_word_camel_terms():
    raw = "Visit https://example.com/a:b,c or email user@test.org about JavaScript, TypeScript, FastAPI and 1,000 items at 12:30."
    cleaned = normalize_source_text(raw)
    assert "https://example.com/a:b,c" in cleaned
    assert "user@test.org" in cleaned
    assert "JavaScript" in cleaned
    assert "TypeScript" in cleaned
    assert "FastAPI" in cleaned
    assert "1,000" in cleaned
    assert "12:30" in cleaned


def test_normalize_unwraps_hyphenated_line_breaks_and_preserves_paragraphs_and_lists():
    raw = (
        "First para-\ngraph line one\ncontinues here.\n\n"
        "- Item one\n"
        "- Item two\n"
        "- Item three"
    )
    cleaned = normalize_source_text(raw)
    assert "paragraph line one continues here." in cleaned
    assert "- Item one\n- Item two\n- Item three" in cleaned


def test_clean_translated_text_removes_punctuation_artifacts_and_decodes_entities():
    src = "Hello, world! That's great (really)."
    dirty = "Akkam, . Kun &quot;baay&#39;ee&quot; gaarii dha (dhuguma ) .."
    cleaned = clean_translated_text(dirty, source_text=src, target_language="om")
    assert ", ." not in cleaned
    assert ".." not in cleaned
    assert "&quot;" not in cleaned
    assert "&#39;" not in cleaned
    assert '(dhuguma).' in cleaned or "(dhuguma)" in cleaned
    # French preserves narrow/space before colon and exclamation mark
    fr_out = clean_translated_text("Bonjour ! Voici : le texte .", source_text="Hello! Here: text.", target_language="fr")
    assert "Bonjour !" in fr_out
    assert "Voici :" in fr_out
    assert "texte." in fr_out


def test_split_preserving_separators_keeps_paragraph_and_sentence_boundaries():
    p1 = "First sentence here. Second sentence follows cleanly."
    p2 = "Third paragraph starts with useful information. Fourth sentence wraps up."
    text = f"{p1}\n\n{p2}"
    pieces = split_preserving_separators(text, max_len=65)
    assert len(pieces) >= 2
    rebuilt = "".join(f"{sep}{chunk}" for sep, chunk in pieces)
    assert rebuilt == text


# ---------------------------------------------------------------------------
# 2. OCR paragraph grouping tests
# ---------------------------------------------------------------------------

def test_ocr_groups_wrapped_lines_into_heading_plus_paragraph():
    regions = [
        OcrRegion(text="YourPersonalityTraitScores", bbox=[20, 20, 420, 52], confidence=0.95),
        OcrRegion(text="This Big Five assessment measures your", bbox=[20, 74, 480, 96], confidence=0.94),
        OcrRegion(text="scores on five major dimensions of", bbox=[20, 102, 460, 124], confidence=0.94),
        OcrRegion(text="personality:Openness,", bbox=[20, 130, 310, 152], confidence=0.92),
        OcrRegion(text="Conscientiousness,Extraversion,", bbox=[20, 158, 410, 180], confidence=0.91),
        OcrRegion(text="Agreeableness,andNeuroticism", bbox=[20, 186, 405, 208], confidence=0.90),
    ]
    grouped = _group_ocr_regions_into_paragraphs(regions)
    # Heading separate from multi-line body paragraph -> 2 blocks instead of 6 fragments
    assert len(grouped) == 2
    assert grouped[0].text == "Your Personality Trait Scores"
    assert "measures your scores on five major dimensions" in grouped[1].text
    assert "personality: Openness, Conscientiousness, Extraversion," in grouped[1].text


# ---------------------------------------------------------------------------
# 3. Shared router preprocessing & zero-sentinel checks (unit/mocked)
# ---------------------------------------------------------------------------

def test_router_normalizes_input_and_cleans_output_for_text_mode(client: TestClient):
    adapter = provider_registry.get("google_web")
    captured: list[str] = []

    async def _capture(text: str, target_language: str, source_language: str | None = None):
        captured.append(text)
        return TranslationOutput(
            translated_text="Akkam, . Kun qabxii keessan (dhuguma ) ..",
            provider_slug="google_web",
            detected_source_language="en",
            detected_confidence=0.99,
        )

    with (
        patch.object(adapter, "is_configured", return_value=True),
        patch.object(adapter, "translate", side_effect=_capture),
    ):
        res = client.post(
            "/api/v1/translate/text",
            json={
                "text": "YourPersonalityTraitScores\nHello,world!",
                "source_language": "en",
                "target_language": "om",
            },
        )
    assert res.status_code == 200
    assert captured and "Your Personality Trait Scores" in captured[0]
    assert "Hello, world!" in captured[0]
    translated = res.json()["translation"]
    assert ", ." not in translated
    assert ".." not in translated
    assert "jedhu" not in translated


def test_router_uses_identified_mymemory_machine_translation_after_primary_failure(client: TestClient):
    google = provider_registry.get("google_web")
    mymemory = provider_registry.get("mymemory")
    mt_translation = "Akkam jirtu."
    body = {
        "responseStatus": 200,
        "responseData": {"translatedText": mt_translation, "match": 0.65},
        "matches": [
            {
                "translation": mt_translation,
                "created-by": "MT!",
                "reference": "Machine Translation.",
            }
        ],
    }
    with (
        patch.object(google, "is_configured", return_value=True),
        patch.object(
            google,
            "translate",
            new=AsyncMock(
                side_effect=ProviderUnavailableError(
                    "Temporarily rate-limited",
                    code="PROVIDER_RATE_LIMITED",
                )
            ),
        ),
        patch.object(mymemory, "is_configured", return_value=True),
        patch(
            "app.providers.adapters.mymemory.send_with_backoff",
            new=AsyncMock(return_value=httpx.Response(200, json=body)),
        ) as mymemory_request,
    ):
        response = client.post(
            "/api/v1/translate/text",
            json={
                "text": "Hello.",
                "source_language": "en",
                "target_language": "om",
            },
        )
    assert response.status_code == 200
    assert response.json()["provider"] == "mymemory"
    assert response.json()["translation"] == mt_translation
    assert "Machine-generated fallback" in response.json()["quality_notice"]
    assert mymemory_request.await_args.kwargs["params"]["mt"] == "1"


@pytest.mark.parametrize(
    "source_language,target_language,source_text,translation",
    [
        ("en", "om", CAT_DOG_SOURCE, "Adurreen rafaa jirti."),
        ("fr", "ar", "Bonjour tout le monde.", "مرحبا بالجميع."),
    ],
)
def test_configured_google_provider_succeeds_before_mymemory(
    client: TestClient,
    source_language: str,
    target_language: str,
    source_text: str,
    translation: str,
):
    google = provider_registry.get("google_web")
    mymemory = provider_registry.get("mymemory")
    with (
        patch.object(google, "is_configured", return_value=True),
        patch.object(
            google,
            "translate",
            new=AsyncMock(
                return_value=TranslationOutput(
                    translated_text=translation,
                    provider_slug="google_web",
                    detected_source_language=source_language,
                )
            ),
        ) as google_translate,
        patch.object(mymemory, "is_configured", return_value=True),
        patch.object(
            mymemory,
            "translate",
            new=AsyncMock(side_effect=AssertionError("MyMemory must remain a later fallback")),
        ) as mymemory_translate,
    ):
        response = client.post(
            "/api/v1/translate/text",
            json={
                "text": source_text,
                "source_language": source_language,
                "target_language": target_language,
            },
        )

    assert response.status_code == 200
    assert response.json()["provider"] == "google_web"
    assert response.json()["translation"] == translation
    google_translate.assert_awaited_once()
    mymemory_translate.assert_not_awaited()


def test_observed_unsupported_pair_is_cached_and_skipped(client: TestClient):
    google = provider_registry.get("google_web")
    mymemory = provider_registry.get("mymemory")
    google_failure = UnsupportedCapabilityError(
        "Language direction is unsupported.",
        code="UNSUPPORTED_LANGUAGE_PAIR",
    )
    with (
        patch.object(google, "is_configured", return_value=True),
        patch.object(google, "translate", new=AsyncMock(side_effect=google_failure)) as google_translate,
        patch.object(mymemory, "is_configured", return_value=True),
        patch.object(
            mymemory,
            "translate",
            new=AsyncMock(
                return_value=TranslationOutput(
                    translated_text="Traduction française.",
                    provider_slug="mymemory",
                    detected_source_language="en",
                )
            ),
        ) as mymemory_translate,
    ):
        for _ in range(2):
            response = client.post(
                "/api/v1/translate/text",
                json={
                    "text": CAT_DOG_SOURCE,
                    "source_language": "en",
                    "target_language": "fr",
                },
            )
            assert response.status_code == 200
            assert response.json()["provider"] == "mymemory"

    assert google_translate.await_count == 1
    assert mymemory_translate.await_count == 2
    with SessionLocal() as db:
        google_provider = db.query(TranslationProvider).filter_by(slug="google_web").one()
        capability = (
            db.query(LanguageDirectionCapability)
            .filter_by(
                provider_id=google_provider.id,
                source_code="en",
                target_code="fr",
                feature="text",
            )
            .one()
        )
        is_verified = capability.is_verified
        is_supported = capability.is_supported
    assert is_verified
    assert not is_supported


def test_all_rate_limited_providers_are_skipped_during_cooldown(client: TestClient):
    google = provider_registry.get("google_web")
    mymemory = provider_registry.get("mymemory")
    provider_health.note_failure(
        "google_web",
        ProviderUnavailableError("rate limited", code="PROVIDER_RATE_LIMITED"),
    )
    provider_health.note_failure(
        "mymemory",
        ProviderUnavailableError("rate limited", code="PROVIDER_RATE_LIMITED"),
    )
    with (
        patch.object(google, "is_configured", return_value=True),
        patch.object(google, "translate", new=AsyncMock()) as google_translate,
        patch.object(mymemory, "is_configured", return_value=True),
        patch.object(mymemory, "translate", new=AsyncMock()) as mymemory_translate,
    ):
        response = client.post(
            "/api/v1/translate/text",
            json={
                "text": CAT_DOG_SOURCE,
                "source_language": "en",
                "target_language": "om",
            },
        )

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "PROVIDERS_TEMPORARILY_UNAVAILABLE"
    assert response.json()["error"]["details"]["retry_after_seconds"] > 0
    google_translate.assert_not_awaited()
    mymemory_translate.assert_not_awaited()


def test_mymemory_no_match_is_temporarily_skipped_for_that_pair(client: TestClient):
    google = provider_registry.get("google_web")
    mymemory = provider_registry.get("mymemory")
    with (
        patch.object(google, "is_configured", return_value=True),
        patch.object(
            google,
            "translate",
            new=AsyncMock(
                side_effect=ProviderUnavailableError(
                    "Google is temporarily rate-limited.",
                    code="PROVIDER_RATE_LIMITED",
                )
            ),
        ) as google_translate,
        patch.object(mymemory, "is_configured", return_value=True),
        patch.object(
            mymemory,
            "translate",
            new=AsyncMock(
                side_effect=ProviderUnavailableError(
                    "MyMemory has no human-reviewed translation for this language pair.",
                    code="PROVIDER_NO_REVIEWED_TRANSLATION",
                )
            ),
        ) as mymemory_translate,
    ):
        first = client.post(
            "/api/v1/translate/text",
            json={
                "text": CAT_DOG_SOURCE,
                "source_language": "en",
                "target_language": "fr",
            },
        )
        second = client.post(
            "/api/v1/translate/text",
            json={
                "text": CAT_DOG_SOURCE,
                "source_language": "en",
                "target_language": "fr",
            },
        )

    assert first.status_code == 502
    assert second.status_code == 502
    assert second.json()["error"]["code"] == "PROVIDERS_TEMPORARILY_UNAVAILABLE"
    assert second.json()["error"]["details"]["pair_cooldown_providers"][0]["provider"] == "mymemory"
    google_translate.assert_awaited_once()
    mymemory_translate.assert_awaited_once()


@pytest.mark.asyncio
async def test_google_cloud_v3_sends_contextual_segments_and_oromo_code():
    adapter = GoogleCloudTranslateAdapter()
    adapter.settings = SimpleNamespace(
        google_cloud_translate_enabled=True,
        google_translate_api_key="",
        google_cloud_project_id="test-project",
        google_cloud_location="global",
        google_application_credentials="service-account.json",
    )
    texts = [
        "The cat is sleeping.",
        "The little cat is sleeping under the table. The dog is playing outside.",
        (
            "Although the weather changed during the afternoon, the family kept their plans. "
            "The cat slept beneath the table while the dog played outside, and neither animal "
            "was confused with the other."
        ),
    ]
    response_body = {
        "translations": [
            {"translatedText": "Translation one.", "detectedLanguageCode": "en"},
            {"translatedText": "Translation two.", "detectedLanguageCode": "en"},
            {"translatedText": "Translation three.", "detectedLanguageCode": "en"},
        ]
    }
    with (
        patch.object(
            adapter,
            "_service_account_headers",
            new=AsyncMock(return_value={"Authorization": "Bearer test-token"}),
        ),
        patch(
            "app.providers.adapters.google_cloud.send_with_backoff",
            new=AsyncMock(return_value=httpx.Response(200, json=response_body)),
        ) as request,
    ):
        results = await adapter.translate_batch(texts, "om", "en")

    assert adapter.is_configured()
    assert [result.translated_text for result in results] == [
        "Translation one.",
        "Translation two.",
        "Translation three.",
    ]
    assert request.await_args.args[2].endswith("/v3/projects/test-project/locations/global:translateText")
    assert request.await_args.kwargs["headers"] == {"Authorization": "Bearer test-token"}
    assert request.await_args.kwargs["json"]["contents"] == texts
    assert request.await_args.kwargs["json"]["sourceLanguageCode"] == "en"
    assert request.await_args.kwargs["json"]["targetLanguageCode"] == "om"


def test_google_cloud_service_account_token_refresh_is_cached():
    adapter = GoogleCloudTranslateAdapter()
    adapter.settings = SimpleNamespace(
        google_cloud_translate_enabled=True,
        google_translate_api_key="",
        google_cloud_project_id="test-project",
        google_cloud_location="global",
        google_application_credentials="service-account.json",
    )

    class FakeCredentials:
        valid = False
        token = None

        def refresh(self, request):
            assert request.__class__.__name__ == "_TimedGoogleAuthRequest"
            self.token = "refreshed-token"
            self.valid = True

    credentials = FakeCredentials()
    with patch(
        "app.providers.adapters.google_cloud.service_account.Credentials.from_service_account_file",
        return_value=credentials,
    ) as load_credentials:
        assert adapter._service_account_token() == "refreshed-token"
        assert adapter._service_account_token() == "refreshed-token"

    load_credentials.assert_called_once_with(
        "service-account.json",
        scopes=["https://www.googleapis.com/auth/cloud-translation"],
    )


@pytest.mark.asyncio
async def test_google_cloud_v2_api_key_remains_supported():
    adapter = GoogleCloudTranslateAdapter()
    adapter.settings = SimpleNamespace(
        google_cloud_translate_enabled=True,
        google_translate_api_key="test-key",
        google_cloud_project_id="",
        google_cloud_location="global",
        google_application_credentials="",
    )
    with patch(
        "app.providers.adapters.google_cloud.send_with_backoff",
        new=AsyncMock(
            return_value=httpx.Response(
                200,
                json={"data": {"translations": [{"translatedText": "Bonjour."}]}},
            )
        ),
    ) as request:
        output = await adapter.translate("Hello.", "fr", "en")

    assert output.translated_text == "Bonjour."
    assert request.await_args.args[2] == "https://translation.googleapis.com/language/translate/v2"
    assert request.await_args.kwargs["params"] == {"key": "test-key"}


@pytest.mark.asyncio
async def test_google_cloud_v3_language_sync_includes_official_oromo_support():
    adapter = GoogleCloudTranslateAdapter()
    adapter.settings = SimpleNamespace(
        google_cloud_translate_enabled=True,
        google_translate_api_key="",
        google_cloud_project_id="test-project",
        google_cloud_location="global",
        google_application_credentials="service-account.json",
    )
    with (
        patch.object(
            adapter,
            "_service_account_headers",
            new=AsyncMock(return_value={"Authorization": "Bearer test-token"}),
        ),
        patch(
            "app.providers.adapters.google_cloud.send_with_backoff",
            new=AsyncMock(
                return_value=httpx.Response(
                    200,
                    json={
                        "supportedLanguages": [
                            {"languageCode": "en", "displayName": "English"},
                            {"languageCode": "om", "displayName": "Oromo"},
                        ]
                    },
                )
            ),
        ) as request,
    ):
        languages = await adapter.list_supported_languages()

    oromo = next(language for language in languages if language.code == "om")
    assert oromo.supports_source and oromo.supports_target
    assert oromo.features == ["text", "detect", "document"]
    assert request.await_args.args[2].endswith("/locations/global/supportedLanguages?displayLanguageCode=en")


@pytest.mark.asyncio
async def test_google_cloud_v3_rate_limit_is_classified_for_provider_cooldown():
    adapter = GoogleCloudTranslateAdapter()
    adapter.settings = SimpleNamespace(
        google_cloud_translate_enabled=True,
        google_translate_api_key="",
        google_cloud_project_id="test-project",
        google_cloud_location="global",
        google_application_credentials="service-account.json",
    )
    response = httpx.Response(
        403,
        json={
            "error": {
                "status": "RESOURCE_EXHAUSTED",
                "message": "Quota exceeded",
            }
        },
    )
    with (
        patch.object(
            adapter,
            "_service_account_headers",
            new=AsyncMock(return_value={"Authorization": "Bearer test-token"}),
        ),
        patch(
            "app.providers.adapters.google_cloud.send_with_backoff",
            new=AsyncMock(return_value=response),
        ),
    ):
        with pytest.raises(ProviderUnavailableError) as exc_info:
            await adapter.translate("Hello.", "om", "en")

    assert exc_info.value.code == "PROVIDER_RATE_LIMITED"
    assert exc_info.value.details["failure_kind"] == "rate_limit"


@pytest.mark.asyncio
async def test_batch_router_reports_failures_from_each_provider(client: TestClient):
    assert client.get("/api/v1/languages").status_code == 200
    google = provider_registry.get("google_web")
    mymemory = provider_registry.get("mymemory")
    db = SessionLocal()
    try:
        with (
            patch.object(google, "is_configured", return_value=True),
            patch.object(
                google,
                "translate_batch",
                new=AsyncMock(side_effect=ProviderUnavailableError("Temporarily rate-limited")),
            ),
            patch.object(mymemory, "is_configured", return_value=True),
            patch.object(
                mymemory,
                "translate_batch",
                new=AsyncMock(
                    side_effect=ProviderUnavailableError(
                        "MyMemory has no human-reviewed translation for this language pair.",
                        code="PROVIDER_NO_REVIEWED_TRANSLATION",
                    )
                ),
            ),
        ):
            with pytest.raises(ProviderUnavailableError) as exc_info:
                await provider_router.route_translate_batch(
                    db,
                    [CAT_DOG_SOURCE],
                    target_language="om",
                    source_language="en",
                )
    finally:
        db.close()

    failure_details = exc_info.value.details["provider_failures"]
    assert [failure["provider"] for failure in failure_details] == ["google_web", "mymemory"]
    assert "google_web: Temporarily rate-limited" in str(exc_info.value)
    assert "mymemory: MyMemory has no human-reviewed translation" in str(exc_info.value)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "source_text,unreviewed_translation",
    [
        (
            CAT_DOG_SOURCE,
            CAT_DOG_BAD_TRANSLATION,
        ),
        (
            "A red bicycle is parked beside a blue car. The yellow bus is stopping near the station.",
            "A machine-generated result that collapses the bicycle, car, and bus into the same noun.",
        ),
    ],
)
async def test_mymemory_allows_identified_machine_translation_fallback(
    source_text: str,
    unreviewed_translation: str,
):
    body = {
        "responseStatus": 200,
        "responseData": {"translatedText": unreviewed_translation, "match": 0.85},
        "matches": [
            {
                "translation": unreviewed_translation,
                "created-by": "MT!",
                "last-updated-by": "MT!",
                "reference": "Machine Translation.",
                "quality": 70,
            }
        ],
    }
    with patch(
        "app.providers.adapters.mymemory.send_with_backoff",
        new=AsyncMock(return_value=httpx.Response(200, json=body)),
    ) as request:
        output = await MyMemoryAdapter().translate(source_text, "fr", "en")
    assert output.translated_text == unreviewed_translation
    assert "Machine-generated fallback" in output.quality_notice
    assert request.await_args.kwargs["params"]["mt"] == "1"


@pytest.mark.asyncio
async def test_mymemory_prefers_identified_machine_result_over_low_confidence_memory():
    machine_translation = "Bonjour."
    body = {
        "responseStatus": 200,
        "responseData": {"translatedText": "Unrelated community result.", "match": 0.56},
        "matches": [
            {
                "translation": "Unrelated community result.",
                "created-by": "community-contributor",
                "reference": "Community translation",
                "match": 0.56,
            },
            {
                "translation": machine_translation,
                "created-by": "MT!",
                "reference": "Machine Translation.",
                "match": 0.82,
            },
        ],
    }
    with patch(
        "app.providers.adapters.mymemory.send_with_backoff",
        new=AsyncMock(return_value=httpx.Response(200, json=body)),
    ):
        output = await MyMemoryAdapter().translate("Hello.", "fr", "en")
    assert output.translated_text == machine_translation
    assert "Machine-generated fallback" in output.quality_notice


@pytest.mark.asyncio
async def test_mymemory_classifies_unknown_script_language_pair_as_unsupported():
    body = {
        "responseStatus": "403",
        "responseData": {
            "translatedText": "'GAA' IS AN INVALID TARGET LANGUAGE.",
            "match": 0,
        },
        "responseDetails": "'GAA' IS AN INVALID TARGET LANGUAGE.",
        "matches": "",
    }
    with patch(
        "app.providers.adapters.mymemory.send_with_backoff",
        new=AsyncMock(return_value=httpx.Response(200, json=body)),
    ):
        with pytest.raises(UnsupportedCapabilityError) as exc_info:
            await MyMemoryAdapter().translate("Hello", "gaa", "en")
    assert exc_info.value.code == "UNSUPPORTED_LANGUAGE_PAIR"


@pytest.mark.asyncio
async def test_mymemory_machine_fallback_can_be_disabled(monkeypatch: pytest.MonkeyPatch):
    adapter = MyMemoryAdapter()
    monkeypatch.setattr(adapter.settings, "mymemory_machine_translation_enabled", False)
    translation = "Bonjour."
    body = {
        "responseStatus": 200,
        "responseData": {"translatedText": translation, "match": 0.9},
        "matches": [
            {
                "translation": translation,
                "created-by": "MT!",
                "reference": "Machine Translation.",
            }
        ],
    }
    with patch(
        "app.providers.adapters.mymemory.send_with_backoff",
        new=AsyncMock(return_value=httpx.Response(200, json=body)),
    ) as request:
        with pytest.raises(ProviderUnavailableError) as exc_info:
            await adapter.translate("Hello.", "fr", "en")
    assert exc_info.value.code == "PROVIDER_UNVERIFIED_TRANSLATION"
    assert request.await_args.kwargs["params"]["mt"] == "0"


@pytest.mark.asyncio
async def test_mymemory_splits_long_multilingual_text_to_public_api_byte_limit():
    adapter = MyMemoryAdapter()
    text = "Hello 😊 " * 80
    body = {
        "responseStatus": 200,
        "responseData": {"translatedText": "Bonjour.", "match": 0.96},
        "matches": [
            {
                "translation": "Bonjour.",
                "created-by": "community-contributor",
                "reference": "Community translation",
            }
        ],
    }
    with patch(
        "app.providers.adapters.mymemory.send_with_backoff",
        new=AsyncMock(return_value=httpx.Response(200, json=body)),
    ) as request:
        output = await adapter.translate(text, "fr", "en")
    sent_chunks = [
        call.kwargs["params"]["q"] for call in request.await_args_list
    ]
    assert len(sent_chunks) > 1
    assert all(len(chunk.encode("utf-8")) <= 500 for chunk in sent_chunks)
    assert output.translated_text.count("Bonjour.") == len(sent_chunks)


@pytest.mark.asyncio
async def test_mymemory_keeps_human_reviewed_translation_matches():
    body = {
        "responseStatus": 200,
        "responseData": {"translatedText": "Bonjour.", "match": 0.96},
        "matches": [
            {
                "translation": "Bonjour.",
                "created-by": "community-contributor",
                "reference": "Community translation",
                "match": 0.96,
                "quality": 90,
            }
        ],
    }
    with patch(
        "app.providers.adapters.mymemory.send_with_backoff",
        new=AsyncMock(return_value=httpx.Response(200, json=body)),
    ) as request:
        output = await MyMemoryAdapter().translate("Hello.", "fr", "en")
    assert output.translated_text == "Bonjour."
    assert request.await_args.kwargs["params"]["mt"] == "1"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "source_text,bad_body,reason_substring",
    [
        (
            "Hello, how are you today?",
            {
                "responseStatus": 200,
                "responseData": {"translatedText": "Namummaa kee: Nama mudaa hin qabnee?", "match": 0.23},
                "matches": [],
            },
            "confidence",
        ),
        (
            "water",
            {
                "responseStatus": 200,
                "responseData": {
                    "translatedText": "Nyaata, bakka jireenyaa, bishaan, kunuunsa fayyaa bu'uuraa.",
                    "match": 0.95,
                },
                "matches": [],
            },
            "disproportionately long",
        ),
        (
            "Hello",
            {
                "responseStatus": 200,
                "responseData": {"translatedText": "[ترجمة المصطلح: Hello]", "match": 1.0},
                "matches": [],
            },
            "placeholder template",
        ),
    ],
)
async def test_mymemory_rejects_unrelated_and_corrupted_matches(
    source_text: str, bad_body: dict, reason_substring: str
):
    with patch(
        "app.providers.adapters.mymemory.send_with_backoff",
        new=AsyncMock(return_value=httpx.Response(200, json=bad_body)),
    ):
        with pytest.raises(ProviderUnavailableError) as exc_info:
            await MyMemoryAdapter().translate(source_text, "fr", "en")
    assert exc_info.value.code == "PROVIDER_UNVERIFIED_TRANSLATION"
    assert reason_substring in exc_info.value.message.lower()


def test_cooling_down_provider_is_not_masked_by_fallback_unsupported_pair(client: TestClient):
    google = provider_registry.get("google_web")
    mymemory = provider_registry.get("mymemory")
    provider_health.note_failure(
        "google_web",
        ProviderUnavailableError("rate limited", code="PROVIDER_RATE_LIMITED"),
    )
    with (
        patch.object(google, "is_configured", return_value=True),
        patch.object(google, "translate", new=AsyncMock()) as google_translate,
        patch.object(mymemory, "is_configured", return_value=True),
        patch.object(
            mymemory,
            "translate",
            new=AsyncMock(
                side_effect=UnsupportedCapabilityError(
                    "MyMemory skipped",
                    code="UNSUPPORTED_LANGUAGE_PAIR",
                    details={"failure_kind": "unreliable_pair_coverage"},
                )
            ),
        ),
    ):
        res = client.post(
            "/api/v1/translate/text",
            json={"text": "Hello world", "source_language": "en", "target_language": "om"},
        )
    assert res.status_code == 502
    assert res.json()["error"]["code"] == "PROVIDERS_TEMPORARILY_UNAVAILABLE"
    assert res.json()["error"]["details"]["retry_after_seconds"] > 0
    google_translate.assert_not_awaited()
    # Soft unreliable_pair_coverage must NOT be permanently persisted as unsupported in DB
    with SessionLocal() as db:
        mm = db.query(TranslationProvider).filter_by(slug="mymemory").one()
        cached = (
            db.query(LanguageDirectionCapability)
            .filter_by(provider_id=mm.id, source_code="en", target_code="om", feature="text")
            .first()
        )
        assert cached is None


def test_provider_code_mappings_and_output_validation():
    from app.providers.adapters.amazon import AmazonTranslateAdapter
    from app.providers.adapters.azure import AzureTranslatorAdapter
    from app.providers.adapters.deepl import DeepLAdapter
    from app.providers.adapters.libretranslate import LibreTranslateAdapter
    from app.utils.text_processing import validate_translation_output

    azure = AzureTranslatorAdapter()
    assert azure._to_provider_code("tl") == "fil"
    assert azure._to_provider_code("no") == "nb"
    assert azure._to_provider_code("fa-AF") == "prs"
    assert azure._from_provider_code("prs") == "fa-AF"

    deepl = DeepLAdapter()
    assert deepl._to_target_code("en") == "EN-US"
    assert deepl._to_target_code("pt") == "PT-BR"
    assert deepl._to_target_code("zh-Hans") == "ZH-HANS"
    assert deepl._to_target_code("zh-Hant") == "ZH-HANT"
    assert deepl._to_target_code("no") == "NB"
    assert "detect" not in deepl.supported_features

    lt = LibreTranslateAdapter()
    assert lt._to_provider_code("zh-tw") == "zt"
    assert lt._to_provider_code("pt-BR") == "pt-BR"

    aws = AmazonTranslateAdapter()
    assert aws._to_provider_code("zh-Hans") == "zh"
    assert aws._to_provider_code("zh-Hant") == "zh-TW"
    assert aws._to_provider_code("nb") == "no"
    assert "detect" not in aws.supported_features

    assert validate_translation_output("<!DOCTYPE html><html>Error</html>", source_text="Hello") is not None
    assert validate_translation_output("MYMEMORY WARNING: quota exceeded", source_text="Hello") is not None
    assert validate_translation_output("[Term translation: Hello]", source_text="Hello") is not None
    assert validate_translation_output("   ", source_text="Hello") is not None
    assert validate_translation_output("Bonjour", source_text="Hello") is None
    assert validate_translation_output("AbayaAI", source_text="AbayaAI") is None


def test_router_case_insensitive_language_codes_and_no_auto_leak(client: TestClient):
    google = provider_registry.get("google_web")
    with (
        patch.object(google, "is_configured", return_value=True),
        patch.object(
            google,
            "translate",
            new=AsyncMock(
                return_value=TranslationOutput(
                    translated_text="你好，世界",
                    provider_slug="google_web",
                    detected_source_language="auto",
                )
            ),
        ),
    ):
        res = client.post(
            "/api/v1/translate/text",
            json={"text": "Hello world", "source_language": "AUTO", "target_language": "ZH-HANS"},
        )
    assert res.status_code == 200
    body = res.json()
    assert body["source_language"] == "auto"
    assert body["target_language"] == "zh-Hans"
    assert body["detected_source_language"] is None


@pytest.mark.parametrize(
    "sample,expected_code",
    [
        ("ሰላም፣ ዛሬ እንዴት ነህ?", "am"),
        ("ሰላም፣ ከመይ ኣለኻ? ቐሊል እዩ።", "ti"),
        ("Akkam jirta? Har'a maaltu jira?", "om"),
        ("Subax wanaagsan, ku soo dhawaada AbayaAI.", "so"),
        ("Habari za asubuhi, karibu kwenye jukwaa letu.", "sw"),
        ("مرحباً، كيف حالك اليوم؟", "ar"),
        ("ہیلو، آج آپ کیسے ہیں؟", "ur"),
        ("سلام، امروز حال شما چطور است؟", "fa"),
        ("بەیانیتان باش هاوڕێم.", "ckb"),
        ("שלום, מה שלומך היום?", "he"),
        ("欢迎使用我们的全球翻译平台。", "zh-Hans"),
        ("歡迎使用我們的全球翻譯平台。", "zh-Hant"),
        ("こんにちは、お元気ですか？", "ja"),
        ("안녕하세요, 오늘 기분이 어떠세요?", "ko"),
        ("नमस्ते, आज आप कैसे हैं?", "hi"),
        ("Привет, как дела сегодня?", "ru"),
        ("Привіт, як справи сьогодні?", "uk"),
        ("Good morning, welcome to our translation platform.", "en"),
        ("Bonjour, comment allez-vous aujourd'hui ?", "fr"),
        ("Buenos días, gracias por usar nuestra plataforma.", "es"),
        ("Guten Morgen, wie geht es Ihnen heute?", "de"),
        ("Bom dia, obrigado por usar a nossa plataforma.", "pt"),
        ("Merhaba, bugün nasılsınız?", "tr"),
    ],
)
def test_offline_local_detection_covers_global_scripts_and_languages(sample: str, expected_code: str):
    from app.services.local_language_detection import detect_language_locally

    det = detect_language_locally(sample)
    assert det is not None, f"Failed to detect {expected_code} for {sample!r}"
    assert det.language_code == expected_code, f"Expected {expected_code}, got {det.language_code} for {sample!r}"


@pytest.mark.parametrize(
    "source_text",
    [
        "Hello.",
        "Good morning.",
        "Thank you.",
        "How are you?",
        "Where are you going?",
        "I love my family.",
        "water",
        "house",
        "I am fine, thank you.",
        CAT_DOG_SOURCE,
    ],
)
@pytest.mark.asyncio
async def test_mymemory_requests_explicit_machine_fallback_for_english_oromo(source_text: str):
    with patch(
        "app.providers.adapters.mymemory.send_with_backoff",
        new=AsyncMock(
            return_value=httpx.Response(
                200,
                json={
                    "responseStatus": 200,
                    "responseData": {"translatedText": None, "match": None},
                    "matches": [],
                },
            )
        ),
    ) as request:
        with pytest.raises(UnsupportedCapabilityError) as exc_info:
            await MyMemoryAdapter().translate(source_text, "om", "en")

    assert exc_info.value.code == "UNSUPPORTED_LANGUAGE_PAIR"
    assert exc_info.value.details["failure_kind"] == "unreliable_pair_coverage"
    request.assert_awaited_once()
    assert request.await_args.kwargs["params"]["mt"] == "1"


@pytest.mark.asyncio
async def test_mymemory_reports_when_no_human_translation_is_available():
    body = {
        "responseStatus": 200,
        "responseData": {"translatedText": None, "match": None},
        "matches": [],
    }
    with patch(
        "app.providers.adapters.mymemory.send_with_backoff",
        new=AsyncMock(return_value=httpx.Response(200, json=body)),
    ) as request:
        with pytest.raises(ProviderUnavailableError) as exc_info:
            await MyMemoryAdapter().translate(CAT_DOG_SOURCE, "fr", "en")
    assert exc_info.value.code == "PROVIDER_NO_REVIEWED_TRANSLATION"
    assert request.await_args.kwargs["params"]["mt"] == "1"


# ---------------------------------------------------------------------------
# 4. Live multilingual quality integration tests (real provider, no mocks)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "source_lang,target_lang,text,must_not_contain",
    [
        (
            "en",
            "om",
            (
                "YourPersonalityTraitScores\n"
                "This Big Five assessment measures your\n"
                "scores on five major dimensions of\n"
                "personality:Openness,\n"
                "Conscientiousness,Extraversion,\n"
                "Agreeableness,andNeuroticism\n"
                "(sometimesabbreviatedOCEAN)"
            ),
            ["<<<", "LB_REG", "LB_SEG", ", .", "jedhu\n"],
        ),
        (
            "om",
            "en",
            "Madaalliin kun dimenshiniiwwan gurguddoo shan kanneen akka banaa ta'uu, itti gaafatamummaa, hawaasummaa, waliigaltee fi tasgabbii miiraa irratti hundaa'a.",
            ["<<<", "LB_REG", ", ."],
        ),
        (
            "en",
            "am",
            "Education and modern technology help people communicate clearly across borders. Every language deserves accurate translation.",
            ["<<<", "LB_REG", ", ."],
        ),
        (
            "en",
            "ar",
            "Global communication requires accurate translation that respects meaning, tone, and right-to-left scripts.",
            ["<<<", "LB_REG", ", ."],
        ),
        (
            "ar",
            "en",
            "التكنولوجيا الحديثة تساعد الناس على التواصل بوضوح عبر اللغات والثقافات المختلفة.",
            ["<<<", "LB_REG", ", ."],
        ),
        (
            "en",
            "fr",
            "Good morning! This multilingual platform preserves paragraphs, punctuation, and technical terms.",
            ["<<<", "LB_REG", ", ."],
        ),
        (
            "en",
            "es",
            "Long documents should be split at sentence boundaries so grammar and context remain natural.",
            ["<<<", "LB_REG", ", ."],
        ),
        (
            "en",
            "ja",
            "This system translates text, documents, images, and audio using one shared engine.",
            ["<<<", "LB_REG"],
        ),
    ],
)
def test_live_multilingual_translations_no_artifacts(
    client: TestClient,
    source_lang: str,
    target_lang: str,
    text: str,
    must_not_contain: list[str],
):
    if os.environ.get("RUN_LIVE_TRANSLATION_TESTS", "1") != "1":
        pytest.skip("Live translation tests disabled via RUN_LIVE_TRANSLATION_TESTS=0")
    adapter = provider_registry.get("google_web")
    with patch.object(adapter, "is_configured", return_value=True):
        res = client.post(
            "/api/v1/translate/text",
            json={"text": text, "source_language": source_lang, "target_language": target_lang},
        )
    assert res.status_code == 200, res.text
    out = res.json()["translation"]
    assert out.strip()
    assert out.strip().lower() != text.strip().lower()
    for bad in must_not_contain:
        assert bad not in out, f"Found artifact {bad!r} in {source_lang}->{target_lang} output: {out!r}"


def test_live_long_multi_paragraph_preserves_structure_en_to_om(client: TestClient):
    if os.environ.get("RUN_LIVE_TRANSLATION_TESTS", "1") != "1":
        pytest.skip("Live translation tests disabled via RUN_LIVE_TRANSLATION_TESTS=0")
    p1 = (
        "Artificial intelligence is transforming education, healthcare, and international business. "
        "Clear translation allows researchers and students to share knowledge across borders."
    )
    p2 = (
        "A reliable translation platform must handle long paragraphs without dropping sentences or repeating phrases. "
        "It must also preserve paragraph breaks, punctuation, and Unicode characters across writing systems."
    )
    p3 = (
        "In addition to text translation, users rely on document, image, and audio translation workflows "
        "that share one consistent translation engine."
    )
    source = f"{p1}\n\n{p2}\n\n{p3}"
    adapter = provider_registry.get("google_web")
    with patch.object(adapter, "is_configured", return_value=True):
        res = client.post(
            "/api/v1/translate/text",
            json={"text": source, "source_language": "en", "target_language": "om"},
        )
    assert res.status_code == 200, res.text
    out = res.json()["translation"]
    assert out.count("\n\n") == 2, f"Expected 3 paragraphs preserved, got: {out!r}"
    assert "<<<" not in out
    assert ", ." not in out
