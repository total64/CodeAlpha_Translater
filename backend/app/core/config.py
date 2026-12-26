from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_name: str = "AbayaAI Multilingual Translation Platform"
    app_env: str = "development"
    debug: bool = True
    api_v1_prefix: str = "/api/v1"
    allowed_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173"
    max_text_length: int = 10000
    max_upload_size_mb: int = 20
    upload_expiry_hours: int = 24
    upload_storage_dir: str = "./storage/uploads"

    # Database (defaults to SQLite for local dev; PostgreSQL in production)
    database_url: str = "sqlite:///./global_translator.db"

    # Redis / Celery
    redis_url: str = ""
    celery_broker_url: str = ""
    celery_result_backend: str = ""
    jobs_inline_fallback: bool = True

    # Rate Limiting
    rate_limit_requests_per_minute: int = 120
    rate_limit_translate_per_minute: int = 40

    # Google Cloud Translation v3
    google_cloud_translate_enabled: bool = False
    google_cloud_project_id: str = ""
    google_cloud_location: str = "global"
    google_application_credentials: str = ""
    google_translate_api_key: str = ""

    # Microsoft Azure AI Translator
    azure_translator_enabled: bool = False
    azure_translator_key: str = ""
    azure_translator_region: str = "global"
    azure_translator_endpoint: str = "https://api.cognitive.microsofttranslator.com"

    # DeepL
    deepl_enabled: bool = False
    deepl_api_key: str = ""
    deepl_api_url: str = "https://api-free.deepl.com"

    # Amazon Translate
    amazon_translate_enabled: bool = False
    aws_access_key_id: str = ""
    aws_secret_access_key: str = ""
    aws_region: str = "us-east-1"

    # LibreTranslate (self-hosted)
    libretranslate_enabled: bool = False
    libretranslate_url: str = "http://localhost:5000"
    libretranslate_api_key: str = ""

    # Zero-Key Live Translation Engine (enabled by default so real translations work immediately)
    google_web_translate_enabled: bool = True

    # Secondary public fallback
    mymemory_enabled: bool = True
    mymemory_email: str = ""
    mymemory_machine_translation_enabled: bool = True

    # OCR
    ocr_provider: str = "auto"
    tesseract_cmd: str = ""
    google_vision_api_key: str = ""
    azure_vision_key: str = ""
    azure_vision_endpoint: str = ""
    ocr_space_api_key: str = ""

    # Speech
    azure_speech_key: str = ""
    azure_speech_region: str = ""
    google_speech_api_key: str = ""
    openai_audio_api_key: str = ""
    edge_tts_enabled: bool = True

    @property
    def cors_origins(self) -> List[str]:
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()]

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_size_mb * 1024 * 1024

    @property
    def upload_path(self) -> Path:
        p = Path(self.upload_storage_dir).resolve()
        p.mkdir(parents=True, exist_ok=True)
        return p

    @field_validator("api_v1_prefix")
    @classmethod
    def ensure_leading_slash(cls, v: str) -> str:
        return v if v.startswith("/") else f"/{v}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
