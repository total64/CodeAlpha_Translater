from __future__ import annotations

import time
import uuid

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import AppError, ValidationAppError
from app.database.models import ProviderUsageRecord, TranslationRequest
from app.schemas.schemas import DetectResponse, TranslateRequest, TranslateResponse
from app.services.language_service import get_language_by_code
from app.services.provider_router import provider_router
from app.utils.text_processing import normalize_source_text


async def execute_translation(
    db: Session,
    payload: TranslateRequest,
    request_id: str,
) -> TranslateResponse:
    settings = get_settings()
    cleaned_text = payload.text.strip()
    if not cleaned_text:
        raise ValidationAppError("Input text cannot be empty.", code="EMPTY_INPUT")
    if len(cleaned_text) > settings.max_text_length:
        raise ValidationAppError(
            f"Text exceeds maximum allowed length of {settings.max_text_length} characters.",
            code="INPUT_TOO_LONG",
        )

    target_lang = get_language_by_code(db, payload.target_language)
    if not target_lang:
        raise ValidationAppError(
            f"Target language '{payload.target_language}' is not in the language catalogue.",
            code="UNSUPPORTED_LANGUAGE",
        )

    canonical_source = "auto"
    if payload.source_language and payload.source_language.lower() != "auto":
        src_lang = get_language_by_code(db, payload.source_language)
        if not src_lang:
            raise ValidationAppError(
                f"Source language '{payload.source_language}' is not in the language catalogue.",
                code="UNSUPPORTED_LANGUAGE",
            )
        canonical_source = src_lang.code

    started = time.monotonic()
    req_record = TranslationRequest(
        request_id=request_id or f"req_{uuid.uuid4().hex[:16]}",
        source_language=canonical_source,
        target_language=target_lang.code,
        feature=payload.feature,
        status="pending",
        char_count=len(cleaned_text),
    )
    db.add(req_record)
    db.flush()

    try:
        output = await provider_router.route_translate(
            db=db,
            text=cleaned_text,
            target_language=target_lang.code,
            source_language=canonical_source,
            feature=payload.feature,
            preferred_provider=payload.preferred_provider,
        )
    except AppError as exc:
        latency_ms = int((time.monotonic() - started) * 1000)
        req_record.status = "unsupported" if exc.code == "UNSUPPORTED_LANGUAGE_PAIR" else "failed"
        req_record.error_code = exc.code
        req_record.latency_ms = latency_ms
        db.commit()
        raise

    latency_ms = int((time.monotonic() - started) * 1000)
    req_record.status = "completed"
    req_record.provider_slug = output.provider_slug
    req_record.detected_source_language = output.detected_source_language
    req_record.latency_ms = latency_ms

    db.add(
        ProviderUsageRecord(
            provider_slug=output.provider_slug,
            feature=payload.feature,
            source_language=output.detected_source_language or payload.source_language,
            target_language=target_lang.code,
            characters=len(cleaned_text),
            requests=1,
            success=True,
            latency_ms=latency_ms,
        )
    )
    db.commit()

    return TranslateResponse(
        request_id=req_record.request_id,
        status="completed",
        source_language=canonical_source,
        detected_source_language=output.detected_source_language,
        detected_confidence=output.detected_confidence,
        target_language=target_lang.code,
        translation=output.translated_text,
        provider=output.provider_slug,
        latency_ms=latency_ms,
        quality_notice=output.quality_notice,
        machine_generated=True,
    )


async def execute_detection(db: Session, text: str, request_id: str) -> DetectResponse:
    cleaned = normalize_source_text(text.strip(), unwrap_lines=True, fix_ocr_spacing=True)
    if not cleaned:
        raise ValidationAppError("Text cannot be empty for language detection.", code="EMPTY_INPUT")
    output = await provider_router.route_detect(db, cleaned)
    lang = get_language_by_code(db, output.language_code)
    return DetectResponse(
        request_id=request_id,
        language_code=output.language_code,
        language_name=lang.display_name if lang else output.language_code,
        confidence=output.confidence,
        provider=output.provider_slug,
    )
