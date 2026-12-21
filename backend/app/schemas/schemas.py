from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field


# --- Languages & Capabilities ---
class LanguageCapabilitySummary(BaseModel):
    text: bool = False
    detect: bool = False
    document: bool = False
    ocr: bool = False
    stt: bool = False
    tts: bool = False
    conversation: bool = False


class LanguageResponse(BaseModel):
    id: str
    code: str
    iso_639_1: Optional[str] = None
    iso_639_3: Optional[str] = None
    display_name: str
    native_name: str
    script: str
    direction: str
    region_or_variant: Optional[str] = None
    family: Optional[str] = None
    aliases: list[str] = Field(default_factory=list)
    quality_status: str
    quality_notes: Optional[str] = None
    capabilities: LanguageCapabilitySummary = Field(default_factory=LanguageCapabilitySummary)
    providers: list[str] = Field(default_factory=list)


class CapabilityMatrixEntry(BaseModel):
    language_code: str
    provider_slug: str
    feature: str
    supports_source: bool
    supports_target: bool
    is_verified: bool
    quality_status: str
    checked_at: Optional[datetime] = None


# --- Translation & Detection ---
class DetectRequest(BaseModel):
    text: str = Field(min_length=1, max_length=10000)


class DetectResponse(BaseModel):
    request_id: str
    language_code: str
    language_name: Optional[str] = None
    confidence: Optional[float] = None
    provider: str


class TranslateRequest(BaseModel):
    text: str = Field(min_length=1, max_length=10000)
    source_language: str = "auto"
    target_language: str
    feature: str = "text"
    preferred_provider: Optional[str] = None


class TranslateResponse(BaseModel):
    request_id: str
    status: str = "completed"
    source_language: str
    detected_source_language: Optional[str] = None
    detected_confidence: Optional[float] = None
    target_language: str
    translation: str
    provider: str
    latency_ms: int
    quality_notice: Optional[str] = None
    machine_generated: bool = True


# --- Jobs (Documents) ---
class ProcessingJobResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    job_type: str
    status: str
    progress: int
    source_language: str
    target_language: str
    detected_source_language: Optional[str] = None
    provider_slug: Optional[str] = None
    formatting_preserved: bool
    result_metadata: dict[str, Any] = Field(default_factory=dict)
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    expires_at: datetime
    created_at: datetime
    updated_at: datetime


# --- Speech ---
class SpeechSynthesizeRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    language: str
    voice: Optional[str] = None
