from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, utc_now


def _uuid() -> str:
    return str(uuid.uuid4())


# 1. Languages
class Language(Base, TimestampMixin):
    __tablename__ = "languages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)  # BCP 47
    iso_639_1: Mapped[Optional[str]] = mapped_column(String(10), nullable=True, index=True)
    iso_639_3: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    native_name: Mapped[str] = mapped_column(String(160), nullable=False)
    script: Mapped[str] = mapped_column(String(64), default="Latin", nullable=False)
    direction: Mapped[str] = mapped_column(String(8), default="ltr", nullable=False)  # ltr | rtl
    region_or_variant: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    family: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    quality_status: Mapped[str] = mapped_column(String(32), default="unverified", nullable=False)
    quality_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    last_verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    aliases: Mapped[list["LanguageAlias"]] = relationship(
        "LanguageAlias", back_populates="language", cascade="all, delete-orphan"
    )
    provider_capabilities: Mapped[list["ProviderLanguageCapability"]] = relationship(
        "ProviderLanguageCapability", back_populates="language", cascade="all, delete-orphan"
    )


# 2. Language Aliases
class LanguageAlias(Base):
    __tablename__ = "language_aliases"
    __table_args__ = (UniqueConstraint("language_id", "alias", name="uq_language_alias"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    language_id: Mapped[str] = mapped_column(ForeignKey("languages.id", ondelete="CASCADE"), nullable=False, index=True)
    alias: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    alias_type: Mapped[str] = mapped_column(String(32), default="common", nullable=False)

    language: Mapped["Language"] = relationship("Language", back_populates="aliases")


# 3. Translation Providers
class TranslationProvider(Base, TimestampMixin):
    __tablename__ = "translation_providers"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    slug: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    provider_type: Mapped[str] = mapped_column(String(32), default="cloud_api", nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_configured: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    priority: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    health_status: Mapped[str] = mapped_column(String(32), default="unconfigured", nullable=False)
    supported_features: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    privacy_summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    pricing_notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    docs_url: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    region: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    last_health_check_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_sync_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


# 4. Provider Language Capabilities (per language, per feature/modality)
class ProviderLanguageCapability(Base, TimestampMixin):
    __tablename__ = "provider_language_capabilities"
    __table_args__ = (
        UniqueConstraint("provider_id", "language_id", "feature", name="uq_provider_lang_feature"),
        Index("ix_plc_feature_verified", "feature", "is_verified"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    provider_id: Mapped[str] = mapped_column(ForeignKey("translation_providers.id", ondelete="CASCADE"), nullable=False, index=True)
    language_id: Mapped[str] = mapped_column(ForeignKey("languages.id", ondelete="CASCADE"), nullable=False, index=True)
    provider_language_code: Mapped[str] = mapped_column(String(48), nullable=False)
    feature: Mapped[str] = mapped_column(String(32), nullable=False)
    supports_source: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    supports_target: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    quality_status: Mapped[str] = mapped_column(String(32), default="unverified", nullable=False)
    checked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    language: Mapped["Language"] = relationship("Language", back_populates="provider_capabilities")


# 5. Language Direction Capabilities (explicit A -> B directional matrix)
class LanguageDirectionCapability(Base, TimestampMixin):
    __tablename__ = "language_direction_capabilities"
    __table_args__ = (
        UniqueConstraint("provider_id", "source_code", "target_code", "feature", name="uq_direction_cap"),
        Index("ix_ldc_pair_feature", "source_code", "target_code", "feature"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    provider_id: Mapped[str] = mapped_column(ForeignKey("translation_providers.id", ondelete="CASCADE"), nullable=False, index=True)
    source_code: Mapped[str] = mapped_column(String(32), nullable=False)
    target_code: Mapped[str] = mapped_column(String(32), nullable=False)
    feature: Mapped[str] = mapped_column(String(32), default="text", nullable=False)
    is_supported: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    quality_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    checked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


# 6. Translation Requests (non-sensitive operational metadata only)
class TranslationRequest(Base):
    __tablename__ = "translation_requests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    request_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    source_language: Mapped[str] = mapped_column(String(32), nullable=False)
    detected_source_language: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    target_language: Mapped[str] = mapped_column(String(32), nullable=False)
    feature: Mapped[str] = mapped_column(String(32), default="text", nullable=False, index=True)
    provider_slug: Mapped[Optional[str]] = mapped_column(String(50), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False, index=True)
    error_code: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    char_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    latency_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False, index=True)


# 7. Uploaded Files (temporary artifacts with automatic expiry)
class UploadedFile(Base):
    __tablename__ = "uploaded_files"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    stored_filename: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    content_type: Mapped[str] = mapped_column(String(120), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    file_purpose: Mapped[str] = mapped_column(String(32), nullable=False)  # document | image | audio | output
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


# 8. Processing Jobs (documents & batch tasks)
class ProcessingJob(Base, TimestampMixin):
    __tablename__ = "processing_jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    job_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), default="queued", nullable=False, index=True)
    progress: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    source_language: Mapped[str] = mapped_column(String(32), nullable=False)
    target_language: Mapped[str] = mapped_column(String(32), nullable=False)
    detected_source_language: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    provider_slug: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    input_file_id: Mapped[Optional[str]] = mapped_column(ForeignKey("uploaded_files.id", ondelete="SET NULL"), nullable=True)
    output_file_id: Mapped[Optional[str]] = mapped_column(ForeignKey("uploaded_files.id", ondelete="SET NULL"), nullable=True)
    result_metadata: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    error_code: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    formatting_preserved: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


# 9. Provider Usage Records (non-sensitive operational metrics)
class ProviderUsageRecord(Base):
    __tablename__ = "provider_usage_records"
    __table_args__ = (Index("ix_usage_provider_created", "provider_slug", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    provider_slug: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    feature: Mapped[str] = mapped_column(String(32), nullable=False)
    source_language: Mapped[str] = mapped_column(String(32), nullable=False)
    target_language: Mapped[str] = mapped_column(String(32), nullable=False)
    characters: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    requests: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    success: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    latency_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    estimated_cost_usd: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
