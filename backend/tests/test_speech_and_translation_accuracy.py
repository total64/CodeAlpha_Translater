from __future__ import annotations

import base64
import io
import os
import tempfile
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

_tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
_tmp.close()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp.name}"
os.environ["GOOGLE_WEB_TRANSLATE_ENABLED"] = "true"

from app.core.exceptions import UnsupportedCapabilityError  # noqa: E402
from app.core.rate_limit import rate_limiter  # noqa: E402
from app.database.connection import SessionLocal  # noqa: E402
from app.database.models import TranslationProvider  # noqa: E402
from app.main import app  # noqa: E402
from app.providers.adapters.google_web import GoogleWebTranslateAdapter  # noqa: E402
from app.providers.base import TranslationOutput  # noqa: E402
from app.providers.registry import provider_registry  # noqa: E402
from app.services.provider_health import provider_health  # noqa: E402
from app.services import speech_service  # noqa: E402
from app.utils.text_processing import (  # noqa: E402
    clean_translated_text,
    normalize_source_text,
    prepare_text_for_tts,
)

# Representative voice fixture mirroring real Microsoft Edge Neural TTS voice catalogue
MOCK_EDGE_VOICES = [
    {"short_name": "am-ET-AmehaNeural", "locale": "am-ET", "gender": "Male", "friendly_name": "Amharic"},
    {"short_name": "am-ET-MekdesNeural", "locale": "am-ET", "gender": "Female", "friendly_name": "Amharic"},
    {"short_name": "ar-DZ-AminaNeural", "locale": "ar-DZ", "gender": "Female", "friendly_name": "Arabic DZ"},
    {"short_name": "ar-EG-SalmaNeural", "locale": "ar-EG", "gender": "Female", "friendly_name": "Arabic EG"},
    {"short_name": "ar-SA-HamedNeural", "locale": "ar-SA", "gender": "Male", "friendly_name": "Arabic SA"},
    {"short_name": "ar-SA-ZariyahNeural", "locale": "ar-SA", "gender": "Female", "friendly_name": "Arabic SA"},
    {"short_name": "de-AT-IngridNeural", "locale": "de-AT", "gender": "Female", "friendly_name": "German AT"},
    {"short_name": "de-DE-TanjaNeural", "locale": "de-DE", "gender": "Female", "friendly_name": "German DE"},
    {"short_name": "en-AU-WilliamMultilingualNeural", "locale": "en-AU", "gender": "Male", "friendly_name": "English AU"},
    {"short_name": "en-GB-SoniaNeural", "locale": "en-GB", "gender": "Female", "friendly_name": "English GB"},
    {"short_name": "en-US-AriaNeural", "locale": "en-US", "gender": "Female", "friendly_name": "English US"},
    {"short_name": "en-US-AvaNeural", "locale": "en-US", "gender": "Female", "friendly_name": "English US"},
    {"short_name": "es-AR-ElenaNeural", "locale": "es-AR", "gender": "Female", "friendly_name": "Spanish AR"},
    {"short_name": "es-ES-ElviraNeural", "locale": "es-ES", "gender": "Female", "friendly_name": "Spanish ES"},
    {"short_name": "es-MX-DaliaNeural", "locale": "es-MX", "gender": "Female", "friendly_name": "Spanish MX"},
    {"short_name": "fa-IR-DilaraNeural", "locale": "fa-IR", "gender": "Female", "friendly_name": "Persian IR"},
    {"short_name": "fil-PH-AngeloNeural", "locale": "fil-PH", "gender": "Male", "friendly_name": "Filipino"},
    {"short_name": "fil-PH-BlessicaNeural", "locale": "fil-PH", "gender": "Female", "friendly_name": "Filipino"},
    {"short_name": "fr-BE-CharlineNeural", "locale": "fr-BE", "gender": "Female", "friendly_name": "French BE"},
    {"short_name": "fr-CA-SylvieNeural", "locale": "fr-CA", "gender": "Female", "friendly_name": "French CA"},
    {"short_name": "fr-FR-YvetteNeural", "locale": "fr-FR", "gender": "Female", "friendly_name": "French FR"},
    {"short_name": "he-IL-HilaNeural", "locale": "he-IL", "gender": "Female", "friendly_name": "Hebrew"},
    {"short_name": "iu-Cans-CA-SiqiniqNeural", "locale": "iu-Cans-CA", "gender": "Female", "friendly_name": "Inuktitut Cans"},
    {"short_name": "iu-Latn-CA-SiqiniqNeural", "locale": "iu-Latn-CA", "gender": "Female", "friendly_name": "Inuktitut Latn"},
    {"short_name": "jv-ID-DimasNeural", "locale": "jv-ID", "gender": "Male", "friendly_name": "Javanese"},
    {"short_name": "ms-MY-OsmanNeural", "locale": "ms-MY", "gender": "Male", "friendly_name": "Malay Latin"},
    {"short_name": "nb-NO-PernilleNeural", "locale": "nb-NO", "gender": "Female", "friendly_name": "Norwegian Bokmal"},
    {"short_name": "nl-BE-ArnaudNeural", "locale": "nl-BE", "gender": "Male", "friendly_name": "Dutch BE"},
    {"short_name": "nl-NL-FennaNeural", "locale": "nl-NL", "gender": "Female", "friendly_name": "Dutch NL"},
    {"short_name": "pt-BR-FranciscaNeural", "locale": "pt-BR", "gender": "Female", "friendly_name": "Portuguese BR"},
    {"short_name": "pt-PT-RaquelNeural", "locale": "pt-PT", "gender": "Female", "friendly_name": "Portuguese PT"},
    {"short_name": "so-SO-UbaxNeural", "locale": "so-SO", "gender": "Female", "friendly_name": "Somali"},
    {"short_name": "sw-KE-ZuriNeural", "locale": "sw-KE", "gender": "Female", "friendly_name": "Swahili KE"},
    {"short_name": "ur-IN-GulNeural", "locale": "ur-IN", "gender": "Female", "friendly_name": "Urdu IN"},
    {"short_name": "ur-PK-UzmaNeural", "locale": "ur-PK", "gender": "Female", "friendly_name": "Urdu PK"},
    {"short_name": "zh-CN-XiaoxiaoNeural", "locale": "zh-CN", "gender": "Female", "friendly_name": "Mandarin CN"},
    {"short_name": "zh-HK-HiuGaaiNeural", "locale": "zh-HK", "gender": "Female", "friendly_name": "Cantonese HK"},
    {"short_name": "zh-TW-HsiaoChenNeural", "locale": "zh-TW", "gender": "Female", "friendly_name": "Mandarin TW"},
]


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
        p = db.query(TranslationProvider).filter_by(slug="google_web").first()
        if p:
            p.is_enabled = True
            p.is_configured = True
            db.commit()
    finally:
        db.close()
    yield
    provider_health.reset()


# ---------------------------------------------------------------------------
# 1. TTS voice matching accuracy (deterministic, zero network)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
@pytest.mark.parametrize(
    "lang_code,expected_voice",
    [
        ("zh-Hans", "zh-CN-XiaoxiaoNeural"),
        ("zh-Hant", "zh-TW-HsiaoChenNeural"),
        ("yue", "zh-HK-HiuGaaiNeural"),
        ("tl", "fil-PH-BlessicaNeural"),
        ("fil", "fil-PH-BlessicaNeural"),
        ("no", "nb-NO-PernilleNeural"),
        ("nb", "nb-NO-PernilleNeural"),
        ("en", "en-US-AvaNeural"),
        ("fr", "fr-FR-YvetteNeural"),
        ("fr-CA", "fr-CA-SylvieNeural"),
        ("es", "es-ES-ElviraNeural"),
        ("de", "de-DE-TanjaNeural"),
        ("ar", "ar-SA-ZariyahNeural"),
        ("nl", "nl-NL-FennaNeural"),
        ("ur", "ur-PK-UzmaNeural"),
        ("pt", "pt-BR-FranciscaNeural"),
        ("pt-BR", "pt-BR-FranciscaNeural"),
        ("he", "he-IL-HilaNeural"),
        ("jv", "jv-ID-DimasNeural"),
        ("iu", "iu-Cans-CA-SiqiniqNeural"),
        ("am", "am-ET-MekdesNeural"),
        ("so", "so-SO-UbaxNeural"),
        ("sw", "sw-KE-ZuriNeural"),
        ("fa-AF", "fa-IR-DilaraNeural"),
    ],
)
async def test_pick_voice_selects_accurate_native_locale(lang_code: str, expected_voice: str):
    with patch("app.services.speech_service._load_tts_voices", new=AsyncMock(return_value=(MOCK_EDGE_VOICES, []))):
        voice, dialect_note = await speech_service.pick_voice_for_language(lang_code)
    assert voice == expected_voice
    if lang_code == "fa-AF":
        assert dialect_note and "fa-IR" in dialect_note


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "unsupported_code",
    [
        "om", "ti", "ha", "yo", "ig", "hy", "sn", "sd", "tg", "tk", "ug", "xh", "bo", "dz", "rw", "mg",
        # Script-distinct & language-distinct codes that must NEVER fall back to base voice:
        "ms-Arab", "pa-Arab", "nn",
    ],
)
async def test_pick_voice_never_falls_back_to_english_or_wrong_script(unsupported_code: str):
    with patch("app.services.speech_service._load_tts_voices", new=AsyncMock(return_value=(MOCK_EDGE_VOICES, []))):
        with pytest.raises(UnsupportedCapabilityError) as exc_info:
            await speech_service.pick_voice_for_language(unsupported_code)
    assert exc_info.value.code == "TTS_LANGUAGE_UNSUPPORTED"
    assert exc_info.value.status_code == 422


@pytest.mark.asyncio
async def test_pick_voice_rejects_mismatched_preferred_voice():
    with patch("app.services.speech_service._load_tts_voices", new=AsyncMock(return_value=(MOCK_EDGE_VOICES, []))):
        with pytest.raises(UnsupportedCapabilityError) as exc_info:
            await speech_service.pick_voice_for_language("ar", preferred_voice="en-US-AriaNeural")
    assert exc_info.value.code == "TTS_VOICE_LANGUAGE_MISMATCH"


@pytest.mark.asyncio
async def test_pick_voice_uses_native_cloud_voice_when_edge_has_no_language():
    cloud_voice = {
        "short_name": "om-ET-AbdiNeural",
        "locale": "om-ET",
        "gender": "Male",
        "friendly_name": "Afaan Oromo",
        "provider": "azure_speech",
    }
    with patch("app.services.speech_service._load_tts_voices", new=AsyncMock(return_value=([cloud_voice], []))):
        selected, _ = await speech_service.pick_voice_for_language("om")
    assert selected == "om-ET-AbdiNeural"


def test_google_voice_ranking_prefers_higher_quality_supported_models():
    voices = [
        {"short_name": "en-US-Standard-A", "locale": "en-US", "provider": "google_cloud_tts"},
        {"short_name": "en-US-Wavenet-A", "locale": "en-US", "provider": "google_cloud_tts"},
        {"short_name": "en-US-Neural2-A", "locale": "en-US", "provider": "google_cloud_tts"},
        {"short_name": "en-US-Chirp3-HD-Leda", "locale": "en-US", "provider": "google_cloud_tts"},
    ]
    ordered = speech_service._sort_locale_voices(voices, "en-US")
    assert [voice["short_name"] for voice in ordered] == [
        "en-US-Chirp3-HD-Leda",
        "en-US-Neural2-A",
        "en-US-Wavenet-A",
        "en-US-Standard-A",
    ]


def test_synthesis_falls_back_to_another_native_provider(client: TestClient):
    voices = [
        {"short_name": "fr-FR-YvetteNeural", "locale": "fr-FR", "provider": "edge_neural_tts"},
        {"short_name": "fr-FR-DeniseNeural", "locale": "fr-FR", "provider": "azure_speech"},
    ]
    valid_mp3 = b"ID3" + (b"\x00" * 128)
    with (
        patch("app.services.speech_service.configured_tts_engines", return_value=["edge_neural_tts", "azure_speech"]),
        patch("app.services.speech_service._load_tts_voices", new=AsyncMock(return_value=(voices, []))),
        patch(
            "app.services.speech_service._synthesize_provider_chunk",
            new=AsyncMock(side_effect=[
                speech_service.ProviderUnavailableError("Edge synthesis failed"),
                valid_mp3,
            ]),
        ) as synthesize,
    ):
        response = client.post(
            "/api/v1/speech/synthesize",
            json={"text": "Bonjour tout le monde.", "language": "fr"},
        )
    assert response.status_code == 200
    assert response.content == valid_mp3
    assert response.headers["X-TTS-Voice"] == "fr-FR-DeniseNeural"
    assert [call.args[0] for call in synthesize.await_args_list] == ["edge_neural_tts", "azure_speech"]


@pytest.mark.asyncio
async def test_google_cloud_tts_sends_the_selected_native_language_and_keeps_key_in_header():
    from app.services.speech_service import _synthesize_provider_chunk

    settings = speech_service.get_settings()
    voice = {
        "short_name": "om-ET-Standard-A",
        "locale": "om-ET",
        "provider": "google_cloud_tts",
    }
    encoded = base64.b64encode(b"ID3" + (b"\x00" * 128)).decode("ascii")
    response = httpx.Response(200, json={"audioContent": encoded})
    with (
        patch.object(settings, "google_speech_api_key", "server-only-test-key"),
        patch("app.services.speech_service._request_tts_provider", new=AsyncMock(return_value=response)) as request,
    ):
        audio = await _synthesize_provider_chunk("google_cloud_tts", "Akkam jirta?", voice)
    assert audio.startswith(b"ID3")
    args, kwargs = request.await_args
    assert args[:3] == (
        "Google Cloud TTS",
        "POST",
        "https://texttospeech.googleapis.com/v1/text:synthesize",
    )
    assert kwargs["headers"]["X-Goog-Api-Key"] == "server-only-test-key"
    assert "server-only-test-key" not in args[2]
    assert kwargs["json"]["voice"] == {"languageCode": "om-ET", "name": "om-ET-Standard-A"}


@pytest.mark.asyncio
async def test_azure_voice_catalogue_filters_to_neural_native_voices():
    settings = speech_service.get_settings()
    catalogue = [
        {
            "ShortName": "om-ET-AbdiNeural",
            "Locale": "om-ET",
            "LocalName": "Afaan Oromo",
            "VoiceType": "Neural",
        },
        {
            "ShortName": "en-US-Standard",
            "Locale": "en-US",
            "LocalName": "English Standard",
            "VoiceType": "Standard",
        },
    ]
    with (
        patch.object(settings, "azure_speech_key", "server-only-azure-key"),
        patch.object(settings, "azure_speech_region", "eastus"),
        patch(
            "app.services.speech_service._request_tts_provider",
            new=AsyncMock(return_value=httpx.Response(200, json=catalogue)),
        ),
    ):
        voices = await speech_service._list_azure_voices(force_refresh=True)
    assert [voice["short_name"] for voice in voices] == ["om-ET-AbdiNeural"]
    assert voices[0]["locale"] == "om-ET"
    assert voices[0]["provider"] == "azure_speech"


@pytest.mark.asyncio
async def test_azure_synthesis_escapes_text_and_keeps_key_in_backend_header():
    from app.services.speech_service import _synthesize_provider_chunk

    settings = speech_service.get_settings()
    voice = {
        "short_name": "om-ET-AbdiNeural",
        "locale": "om-ET",
        "provider": "azure_speech",
    }
    mp3 = b"ID3" + (b"\x00" * 128)
    with (
        patch.object(settings, "azure_speech_key", "server-only-azure-key"),
        patch.object(settings, "azure_speech_region", "eastus"),
        patch(
            "app.services.speech_service._request_tts_provider",
            new=AsyncMock(return_value=httpx.Response(200, content=mp3)),
        ) as request,
    ):
        audio = await _synthesize_provider_chunk("Azure Speech", "Akkam & nagaa?", voice)
    assert audio == mp3
    args, kwargs = request.await_args
    assert args[:3] == (
        "Azure Speech",
        "POST",
        "https://eastus.tts.speech.microsoft.com/cognitiveservices/v1",
    )
    assert kwargs["headers"]["Ocp-Apim-Subscription-Key"] == "server-only-azure-key"
    assert "server-only-azure-key" not in args[2]
    ssml = kwargs["content"].decode("utf-8")
    assert 'xml:lang="om-ET"' in ssml
    assert "Akkam &amp; nagaa?" in ssml


def test_tts_support_endpoint_reports_honestly(client: TestClient):
    with patch("app.services.speech_service._load_tts_voices", new=AsyncMock(return_value=(MOCK_EDGE_VOICES, []))):
        r_om = client.get("/api/v1/speech/tts-support", params={"language": "om"})
        assert r_om.status_code == 200
        body_om = r_om.json()
        assert body_om["supported"] is False
        assert body_om["default_voice"] is None
        assert "English" in body_om["reason"]

        r_zh = client.get("/api/v1/speech/tts-support", params={"language": "zh-Hans"})
        assert r_zh.status_code == 200
        body_zh = r_zh.json()
        assert body_zh["supported"] is True
        assert body_zh["resolved_locale"] == "zh-CN"
        assert body_zh["default_voice"] == "zh-CN-XiaoxiaoNeural"

    cloud_om_voice = {
        "short_name": "om-ET-AbdiNeural",
        "locale": "om-ET",
        "provider": "azure_speech",
    }
    with (
        patch(
            "app.services.speech_service._load_tts_voices",
            new=AsyncMock(return_value=([cloud_om_voice], [])),
        ),
        patch("app.services.speech_service.configured_tts_engines", return_value=["azure_speech"]),
    ):
        response = client.get("/api/v1/speech/tts-support", params={"language": "om"})
    assert response.status_code == 200
    assert response.json()["supported"] is True
    assert response.json()["engine"] == "azure_speech"
    assert response.json()["default_voice"] == "om-ET-AbdiNeural"


def test_speech_status_reports_every_configured_tts_engine(client: TestClient):
    with patch(
        "app.api.routes.speech.configured_tts_engines",
        return_value=["edge_neural_tts", "azure_speech", "google_cloud_tts"],
    ):
        response = client.get("/api/v1/speech/status")
    assert response.status_code == 200
    assert response.json()["tts_server_ready"] is True
    assert response.json()["tts_engine"] == "edge_neural_tts"
    assert response.json()["tts_engines"] == [
        "edge_neural_tts",
        "azure_speech",
        "google_cloud_tts",
    ]


def test_synthesize_rejects_unsupported_language_with_422(client: TestClient):
    with patch("app.services.speech_service._load_tts_voices", new=AsyncMock(return_value=(MOCK_EDGE_VOICES, []))):
        res = client.post(
            "/api/v1/speech/synthesize-url",
            json={"text": "Akkam jirta?", "language": "om"},
        )
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "TTS_LANGUAGE_UNSUPPORTED"


def test_audio_mode_warns_honestly_when_tts_unsupported_and_stt_auto(client: TestClient):
    adapter = provider_registry.get("google_web")
    with (
        patch("app.services.speech_service.transcribe_audio_file", new=AsyncMock(return_value=("Hello world", "en", "google_web_speech"))),
        patch.object(adapter, "is_configured", return_value=True),
        patch.object(
            adapter,
            "translate",
            new=AsyncMock(
                return_value=TranslationOutput(
                    translated_text="Akkam addunyaa",
                    provider_slug="google_web",
                    detected_source_language="en",
                    detected_confidence=0.99,
                )
            ),
        ),
        patch("app.services.speech_service._load_tts_voices", new=AsyncMock(return_value=(MOCK_EDGE_VOICES, []))),
    ):
        res = client.post(
            "/api/v1/translate/audio",
            files={"file": ("clip.wav", io.BytesIO(b"RIFFWAVE"), "audio/wav")},
            data={"source_language": "auto", "target_language": "om"},
        )
    assert res.status_code == 200
    body = res.json()
    assert body["translated_text"] == "Akkam addunyaa"
    assert body["translated_audio_url"] is None
    assert body["tts_voice"] is None
    assert any("en-US" in w for w in body["warnings"])
    assert any("not currently supported" in w or "unavailable" in w.lower() for w in body["warnings"])


# ---------------------------------------------------------------------------
# 2. TTS text normalization & length validation
# ---------------------------------------------------------------------------

def test_prepare_text_for_tts_strips_markdown_urls_and_keeps_punctuation():
    raw = "## Heading\n\n**Hello** [AbayaAI](https://example.com) — visit https://test.org/page! `code`\u200b\n- Item one."
    out = prepare_text_for_tts(raw)
    assert "**" not in out
    assert "##" not in out
    assert "https://" not in out
    assert "\u200b" not in out
    assert "Hello AbayaAI" in out
    assert "Item one." in out
    assert "!" in out


def test_prepare_text_for_tts_preserves_non_latin_sentence_punctuation():
    assert "።" in prepare_text_for_tts("ሰላም። እንዴት ነህ?")
    assert "؟" in prepare_text_for_tts("مرحباً، كيف حالك؟")
    assert "。" in prepare_text_for_tts("こんにちは。お元気ですか？")


# ---------------------------------------------------------------------------
# 3. Translation preprocessing, code mapping & router honesty
# ---------------------------------------------------------------------------

def test_normalize_splits_and_neuroticism_while_protecting_brands_and_code():
    raw = (
        "Agreeableness,andNeuroticism in JavaScript, TypeScript, FastAPI, GitHub, "
        "YouTube, PostgreSQL, iPhone, macOS, AbayaAI, and `myCustomVariable` at https://example.com/a:b."
    )
    out = normalize_source_text(raw)
    assert "Agreeableness, and Neuroticism" in out
    for intact in [
        "JavaScript", "TypeScript", "FastAPI", "GitHub", "YouTube",
        "PostgreSQL", "iPhone", "macOS", "AbayaAI", "`myCustomVariable`",
        "https://example.com/a:b.",
    ]:
        assert intact in out, f"Expected {intact!r} untouched in {out!r}"


def test_clean_translated_text_restores_missing_spaces_and_removes_dup_punct():
    src = "Hello, world: welcome; friend."
    dirty = "Akkam,addunyaa:baga,, nagaan dhufte;; .  "
    out = clean_translated_text(dirty, source_text=src, target_language="om")
    assert "Akkam, addunyaa: baga, nagaan dhufte;" in out
    assert ",," not in out
    assert ";;" not in out
    assert "; ." not in out

    # French preserves non-breaking space before colon/exclamation
    fr = clean_translated_text("Bonjour\xa0! Voici\xa0: un test.", source_text="Hello! Here: a test.", target_language="fr")
    assert "\xa0!" in fr
    assert "\xa0:" in fr


def test_google_web_preserves_native_scripts_and_rejects_unsupported():
    adapter = GoogleWebTranslateAdapter()
    assert adapter._to_provider_code("om") == "om"
    assert adapter._to_provider_code("pa-Arab") == "pa-Arab"
    assert adapter._to_provider_code("ms-Arab") == "ms-Arab"
    assert adapter._to_provider_code("pt-BR") == "pt-BR"
    assert adapter._to_provider_code("fr-CA") == "fr-CA"
    assert adapter._to_provider_code("fa-AF") == "fa-AF"
    assert adapter._to_provider_code("nb") == "nb"
    assert adapter._to_provider_code("kmr") == "kmr"
    assert adapter._to_provider_code("zh-Hans") == "zh-CN"
    assert adapter._to_provider_code("zh-Hant") == "zh-TW"
    assert adapter._to_provider_code("zgh") == "ber"


@pytest.mark.asyncio
async def test_google_web_returns_422_for_known_unsupported_codes():
    adapter = GoogleWebTranslateAdapter()
    for code in ("nah", "nqo", "nn", "syr"):
        with pytest.raises(UnsupportedCapabilityError) as exc_info:
            await adapter.translate("Hello", code, "en")
        assert exc_info.value.code == "UNSUPPORTED_LANGUAGE_PAIR"
        assert exc_info.value.status_code == 422


def test_router_rejects_empty_translation_output(client: TestClient):
    g_adapter = provider_registry.get("google_web")
    m_adapter = provider_registry.get("mymemory")
    with (
        patch.object(g_adapter, "is_configured", return_value=True),
        patch.object(m_adapter, "is_configured", return_value=False),
        patch.object(
            g_adapter,
            "translate",
            new=AsyncMock(
                return_value=TranslationOutput(
                    translated_text="   ",
                    provider_slug="google_web",
                    detected_source_language="en",
                )
            ),
        ),
    ):
        res = client.post(
            "/api/v1/translate/text",
            json={"text": "Hello", "source_language": "en", "target_language": "fr"},
        )
    assert res.status_code == 502


def test_router_preserves_422_when_all_providers_report_unsupported(client: TestClient):
    g_adapter = provider_registry.get("google_web")
    m_adapter = provider_registry.get("mymemory")
    with (
        patch.object(g_adapter, "is_configured", return_value=True),
        patch.object(m_adapter, "is_configured", return_value=False),
        patch.object(
            g_adapter,
            "translate",
            new=AsyncMock(side_effect=UnsupportedCapabilityError("Unsupported", code="UNSUPPORTED_LANGUAGE_PAIR")),
        ),
    ):
        res = client.post(
            "/api/v1/translate/text",
            json={"text": "Hello", "source_language": "en", "target_language": "nah"},
        )
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "UNSUPPORTED_LANGUAGE_PAIR"


# ---------------------------------------------------------------------------
# 4. Live Edge Neural TTS synthesis verification (real MP3 audio bytes)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "lang_code,sample,expected_prefix",
    [
        ("en", "Welcome to AbayaAI.", "en-US-"),
        ("fr", "Bienvenue sur AbayaAI.", "fr-FR-"),
        ("am", "ሰላም፣ እንኳን ደህና መጡ።", "am-ET-"),
        ("so", "Subax wanaagsan.", "so-SO-"),
        ("ar", "مرحباً بكم في منصة الترجمة.", "ar-SA-"),
        ("ja", "AbayaAIへようこそ。", "ja-JP-"),
        ("zh-Hans", "欢迎使用全球翻译平台。", "zh-CN-"),
        ("zh-Hant", "歡迎使用全球翻譯平台。", "zh-TW-"),
        ("tl", "Magandang umaga.", "fil-PH-"),
        ("no", "God morgen.", "nb-NO-"),
    ],
)
def test_live_edge_tts_generates_valid_native_mp3(
    client: TestClient, lang_code: str, sample: str, expected_prefix: str
):
    if os.environ.get("RUN_LIVE_TTS_TESTS", "1") != "1":
        pytest.skip("Live TTS tests disabled")
    res = client.post("/api/v1/speech/synthesize", json={"text": sample, "language": lang_code})
    assert res.status_code == 200, res.text
    assert res.headers["content-type"].startswith("audio/mpeg")
    voice = res.headers.get("X-TTS-Voice", "")
    assert voice.startswith(expected_prefix), f"Expected voice starting with {expected_prefix}, got {voice}"
    body = res.content
    assert len(body) > 1000
    assert body[:3] == b"ID3" or (body[0] == 0xFF and (body[1] & 0xE0) == 0xE0)


def test_live_edge_tts_rejects_om_without_english_fallback(client: TestClient):
    if os.environ.get("RUN_LIVE_TTS_TESTS", "1") != "1":
        pytest.skip("Live TTS tests disabled")
    support = client.get("/api/v1/speech/tts-support", params={"language": "om"}).json()
    if support["supported"]:
        pytest.skip("A configured cloud provider has a native Afaan Oromo voice; covered by the live cloud test.")
    res = client.post("/api/v1/speech/synthesize", json={"text": "Akkam jirta?", "language": "om"})
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "TTS_LANGUAGE_UNSUPPORTED"


def test_live_tts_generates_native_om_audio_when_a_provider_is_configured(client: TestClient):
    if os.environ.get("RUN_LIVE_TTS_TESTS", "1") != "1":
        pytest.skip("Live TTS tests disabled")
    support = client.get("/api/v1/speech/tts-support", params={"language": "om"}).json()
    if not support["supported"]:
        pytest.skip(f"No configured provider currently offers Afaan Oromo: {support['reason']}")
    response = client.post(
        "/api/v1/speech/synthesize",
        json={"text": "Akkam jirta? Nagaan jirtaa?", "language": "om"},
    )
    assert response.status_code == 200, response.text
    assert response.headers["X-TTS-Voice"] == support["default_voice"]
    assert response.content[:3] == b"ID3" or (
        response.content[0] == 0xFF and (response.content[1] & 0xE0) == 0xE0
    )
