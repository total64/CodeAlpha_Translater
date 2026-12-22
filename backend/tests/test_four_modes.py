from __future__ import annotations

import io
import os
import tempfile
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

_tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
_tmp.close()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp.name}"
os.environ["SECRET_KEY"] = "test-secret-key-four-modes-1234567890"
os.environ["GOOGLE_WEB_TRANSLATE_ENABLED"] = "true"

from app.core.exceptions import ProviderUnavailableError  # noqa: E402
from app.core.rate_limit import rate_limiter  # noqa: E402
from app.database.connection import SessionLocal  # noqa: E402
from app.database.models import TranslationProvider  # noqa: E402
from app.main import app  # noqa: E402
from app.providers.base import TranslationOutput  # noqa: E402
from app.providers.registry import provider_registry  # noqa: E402
from app.services.provider_health import provider_health  # noqa: E402
from app.services.ocr_service import OcrExtraction, OcrRegion  # noqa: E402


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(autouse=True)
def _reset(request: pytest.FixtureRequest):
    request.getfixturevalue("client")
    rate_limiter.reset()
    provider_health.reset()
    # Ensure google_web is enabled for mocked tests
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


def _mock_translate(text="Bonjour le monde"):
    return AsyncMock(
        return_value=TranslationOutput(
            translated_text=text,
            provider_slug="google_web",
            detected_source_language="en",
            detected_confidence=0.98,
        )
    )


def test_text_mode_mocked_and_detection(client: TestClient):
    adapter = provider_registry.get("google_web")
    with (
        patch.object(adapter, "is_configured", return_value=True),
        patch.object(adapter, "translate", new=_mock_translate("Hola mundo")),
    ):
        res = client.post(
            "/api/v1/translate/text",
            json={"text": "Hello world", "source_language": "auto", "target_language": "es"},
        )
    assert res.status_code == 200
    body = res.json()
    assert body["translation"] == "Hola mundo"
    assert body["detected_source_language"] == "en"
    assert body["provider"] == "google_web"


def test_document_mode_txt_extract_reconstruct_and_download(client: TestClient):
    adapter = provider_registry.get("google_web")
    sample = b"Welcome to AbayaAI.\n\nThis is a second paragraph."
    mock_batch = AsyncMock(
        return_value=[
            TranslationOutput(
                translated_text="Bienvenue sur AbayaAI.",
                provider_slug="google_web",
                detected_source_language="en",
                detected_confidence=0.98,
            ),
            TranslationOutput(
                translated_text="Ceci est un deuxième paragraphe.",
                provider_slug="google_web",
                detected_source_language="en",
                detected_confidence=0.98,
            ),
        ]
    )
    with (
        patch.object(adapter, "is_configured", return_value=True),
        patch.object(adapter, "translate_batch", new=mock_batch),
    ):
        res = client.post(
            "/api/v1/translate/document",
            files={"file": ("sample.txt", io.BytesIO(sample), "text/plain")},
            data={"source_language": "auto", "target_language": "fr"},
        )
    assert res.status_code == 201
    job = res.json()
    assert job["status"] == "completed"
    downloads = job["result_metadata"]["downloads"]
    assert "txt" in downloads and "docx" in downloads and "pdf" in downloads

    # Verify sentinel-free batch call preserved exact segments
    sent_texts = mock_batch.call_args.kwargs["texts"]
    assert sent_texts == ["Welcome to AbayaAI.", "This is a second paragraph."]
    assert all("<<<" not in t for t in sent_texts)

    # Verify all 3 reconstructed files are actually downloadable
    assert client.get(downloads["txt"]).status_code == 200
    assert client.get(downloads["docx"]).status_code == 200
    assert client.get(downloads["pdf"]).status_code == 200

    # Verify side-by-side segments returned
    assert len(job["result_metadata"]["segments"]) == 2
    assert job["result_metadata"]["segments"][0]["translated"] == "Bienvenue sur AbayaAI."
    assert job["result_metadata"]["segments"][1]["translated"] == "Ceci est un deuxième paragraphe."


def test_document_mode_rejects_invalid_extension(client: TestClient):
    res = client.post(
        "/api/v1/translate/document",
        files={"file": ("malware.exe", io.BytesIO(b"bad"), "application/octet-stream")},
        data={"source_language": "en", "target_language": "fr"},
    )
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "INVALID_FILE_TYPE"


def test_image_mode_ocr_and_translated_overlay_png_jpg(client: TestClient):
    img = Image.new("RGB", (320, 100), color=(255, 255, 255))
    d = ImageDraw.Draw(img)
    d.text((20, 35), "OPEN", fill=(0, 0, 0))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)

    adapter = provider_registry.get("google_web")
    fake_ocr = OcrExtraction(
        engine="rapidocr",
        regions=[OcrRegion(text="OPEN", bbox=[18, 30, 110, 65], confidence=0.96)],
    )
    with (
        patch("app.services.ocr_service.extract_image_regions", new=AsyncMock(return_value=fake_ocr)),
        patch.object(adapter, "is_configured", return_value=True),
        patch.object(
            adapter,
            "translate_batch",
            new=AsyncMock(
                return_value=[
                    TranslationOutput(
                        translated_text="OUVERT",
                        provider_slug="google_web",
                        detected_source_language="en",
                        detected_confidence=0.99,
                    )
                ]
            ),
        ),
    ):
        res = client.post(
            "/api/v1/translate/image",
            files={"file": ("sign.png", buf, "image/png")},
            data={"source_language": "en", "target_language": "fr"},
        )
    assert res.status_code == 200
    body = res.json()
    assert body["ocr_engine"] == "rapidocr"
    assert body["extracted_text"] == "OPEN"
    assert body["translated_text"] == "OUVERT"
    assert body["translated_image_png_url"] is not None
    assert body["translated_image_jpg_url"] is not None

    # Original and generated PNG/JPG serve cleanly
    assert client.get(body["original_image_url"]).status_code == 200
    assert client.get(body["translated_image_png_url"]).status_code == 200
    assert client.get(body["translated_image_jpg_url"]).status_code == 200


def test_audio_mode_stt_translate_and_tts_mocked(client: TestClient):
    adapter = provider_registry.get("google_web")

    def _fake_tts(db, text, lang, voice=None, user=None):
        from pathlib import Path
        from datetime import datetime, timedelta, timezone
        from app.core.config import get_settings
        from app.database.models import UploadedFile

        settings = get_settings()
        p = settings.upload_path / "fake_tts.mp3"
        p.write_bytes(b"ID3FAKE")
        rec = UploadedFile(
            original_filename="translation_es.mp3",
            stored_filename=p.name,
            content_type="audio/mpeg",
            file_size_bytes=7,
            file_purpose="output",
            expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        )
        db.add(rec)
        db.commit()
        return rec, p, "es-ES-ElviraNeural"

    with (
        patch("app.services.speech_service.transcribe_audio_file", new=AsyncMock(return_value=("Good morning", "en", "google_web_speech"))),
        patch.object(adapter, "is_configured", return_value=True),
        patch.object(adapter, "translate", new=_mock_translate("Buenos dias")),
        patch("app.services.speech_service.synthesize_speech_to_file", new=AsyncMock(side_effect=_fake_tts)),
    ):
        res = client.post(
            "/api/v1/translate/audio",
            files={"file": ("clip.wav", io.BytesIO(b"RIFFWAVE"), "audio/wav")},
            data={"source_language": "auto", "target_language": "es"},
        )
    assert res.status_code == 200
    body = res.json()
    assert body["transcript"] == "Good morning"
    assert body["translated_text"] == "Buenos dias"
    assert body["translated_audio_url"] is not None
    assert client.get(body["translated_audio_url"]).status_code == 200


def test_provider_failure_returns_502_not_fake_translation(client: TestClient):
    g_adapter = provider_registry.get("google_web")
    m_adapter = provider_registry.get("mymemory")
    with (
        patch.object(g_adapter, "is_configured", return_value=True),
        patch.object(m_adapter, "is_configured", return_value=True),
        patch.object(g_adapter, "translate", new=AsyncMock(side_effect=ProviderUnavailableError("timeout"))),
        patch.object(m_adapter, "translate", new=AsyncMock(side_effect=ProviderUnavailableError("timeout"))),
    ):
        res = client.post(
            "/api/v1/translate/text",
            json={"text": "Hello", "source_language": "en", "target_language": "fr"},
        )
    assert res.status_code == 502
    assert res.json()["error"]["code"] == "PROVIDER_UNAVAILABLE"
