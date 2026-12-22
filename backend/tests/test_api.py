from __future__ import annotations

import io
import os
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

_tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
_tmp.close()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp.name}"
os.environ["MYMEMORY_ENABLED"] = "false"
os.environ["GOOGLE_WEB_TRANSLATE_ENABLED"] = "false"

from app.core.rate_limit import rate_limiter  # noqa: E402
from app.database.connection import SessionLocal  # noqa: E402
from app.database.models import TranslationProvider  # noqa: E402
from app.main import app  # noqa: E402
from app.services.ocr_service import OcrExtraction, OcrRegion  # noqa: E402
from app.services.provider_health import provider_health  # noqa: E402


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(autouse=True)
def _reset_rate_limit():
    rate_limiter.reset()
    provider_health.reset()


def test_health_and_190_plus_language_catalogue(client: TestClient):
    res = client.get("/api/v1/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["catalogue_languages"] >= 190
    assert body["modes"] == ["text", "document", "image", "audio"]
    assert "X-Request-ID" in res.headers


def test_language_search_native_alias_and_rtl(client: TestClient):
    res_ar = client.get("/api/v1/languages/search", params={"q": "العربية"})
    assert res_ar.status_code == 200
    assert any(l["code"] == "ar" and l["direction"] == "rtl" for l in res_ar.json())

    res_bn = client.get("/api/v1/languages/search", params={"q": "Bangla"})
    assert res_bn.status_code == 200
    assert any(l["code"] == "bn" for l in res_bn.json())

    res_rtl = client.get("/api/v1/languages", params={"direction": "rtl"})
    assert res_rtl.status_code == 200
    assert len(res_rtl.json()) >= 8
    assert all(l["direction"] == "rtl" for l in res_rtl.json())


def test_image_detection_uses_multiline_ocr_text(client: TestClient):
    extracted = OcrExtraction(
        engine="rapidocr",
        regions=[
            OcrRegion(
                text="Bienvenue a Paris.",
                bbox=[0, 0, 300, 30],
            ),
            OcrRegion(
                text="Decouvrez notre belle ville.",
                bbox=[0, 35, 300, 65],
            ),
            OcrRegion(
                text="Profitez de votre visite!",
                bbox=[0, 70, 300, 100],
            ),
        ],
    )
    with (
        patch(
            "app.api.routes.translation.save_upload_record",
            return_value=(None, Path("ocr-test.png")),
        ),
        patch(
            "app.api.routes.translation.extract_image_regions",
            new=AsyncMock(return_value=extracted),
        ),
    ):
        response = client.post(
            "/api/v1/detect/image",
            files={"file": ("sample.png", io.BytesIO(b"image"), "image/png")},
        )

    assert response.status_code == 200
    assert response.json()["language_code"] == "fr"
    assert response.json()["language_name"] == "French"
    assert response.json()["confidence"] is not None


def test_image_detection_uses_later_ocr_context_after_long_prefix(client: TestClient):
    extracted = OcrExtraction(
        engine="rapidocr",
        regions=[
            OcrRegion(
                text=f"REF-{index:03d} / 2026-03-08 / ITEM",
                bbox=[0, index * 20, 200, index * 20 + 15],
            )
            for index in range(120)
        ]
        + [
            OcrRegion(
                text="Las comunidades rurales conservan tradiciones culturales",
                bbox=[0, 2500, 300, 2530],
            ),
            OcrRegion(
                text="transmitidas entre generaciones durante siglos.",
                bbox=[0, 2535, 300, 2565],
            ),
        ],
    )
    with (
        patch(
            "app.api.routes.translation.save_upload_record",
            return_value=(None, Path("ocr-long-test.png")),
        ),
        patch(
            "app.api.routes.translation.extract_image_regions",
            new=AsyncMock(return_value=extracted),
        ),
    ):
        response = client.post(
            "/api/v1/detect/image",
            files={"file": ("sample-long.png", io.BytesIO(b"image"), "image/png")},
        )

    assert response.status_code == 200
    assert response.json()["language_code"] == "es"
    assert response.json()["language_name"] == "Spanish"


def test_translate_unconfigured_provider_returns_honest_503(client: TestClient):
    db = SessionLocal()
    try:
        for p in db.query(TranslationProvider).all():
            p.is_enabled = False
        db.commit()
    finally:
        db.close()

    res = client.post(
        "/api/v1/translate",
        json={"text": "Hello world", "source_language": "en", "target_language": "fr"},
    )
    assert res.status_code == 503
    assert res.json()["error"]["code"] == "PROVIDER_NOT_CONFIGURED"


def test_translate_rejects_empty_and_unknown_language(client: TestClient):
    r_empty = client.post(
        "/api/v1/translate",
        json={"text": "   ", "source_language": "en", "target_language": "fr"},
    )
    assert r_empty.status_code == 422

    r_unknown = client.post(
        "/api/v1/translate",
        json={"text": "Hello", "source_language": "en", "target_language": "zz-INVALID"},
    )
    assert r_unknown.status_code == 422
    assert r_unknown.json()["error"]["code"] == "UNSUPPORTED_LANGUAGE"
