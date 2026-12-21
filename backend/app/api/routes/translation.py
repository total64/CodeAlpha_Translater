from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import NotFoundError
from app.core.rate_limit import client_identifier, rate_limiter
from app.database.connection import get_db
from app.database.models import ProcessingJob
from app.schemas.schemas import (
    DetectRequest,
    DetectResponse,
    ProcessingJobResponse,
    TranslateRequest,
    TranslateResponse,
)
from app.services.document_service import (
    ALLOWED_DOC_EXTENSIONS,
    ALLOWED_DOC_MIMES,
    extract_structured_document,
    process_document_job,
    save_upload_record,
)
from app.services.ocr_service import (
    ALLOWED_IMAGE_EXTENSIONS,
    ALLOWED_IMAGE_MIMES,
    extract_image_regions,
    process_image_translation,
)
from app.services.speech_service import (
    ALLOWED_AUDIO_EXTENSIONS,
    ALLOWED_AUDIO_MIMES,
    process_audio_translation,
    transcribe_audio_file,
)
from app.services.translation_service import execute_detection, execute_translation

router = APIRouter(tags=["Translation (Four Modes)"])


@router.post("/detect", response_model=DetectResponse)
async def detect_language(
    payload: DetectRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    settings = get_settings()
    rate_limiter.check(
        f"detect:{client_identifier(request)}",
        limit=settings.rate_limit_translate_per_minute,
        window_seconds=60,
    )
    req_id = getattr(request.state, "request_id", "req_unknown")
    return await execute_detection(db, payload.text, req_id)


@router.post("/detect/document", response_model=DetectResponse)
async def detect_document_language(
    request: Request,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    rate_limiter.check(f"detect_doc:{client_identifier(request)}", limit=30, window_seconds=60)
    _, path = save_upload_record(db, file, "document", ALLOWED_DOC_EXTENSIONS, ALLOWED_DOC_MIMES)
    db.commit()
    extracted = extract_structured_document(path)
    sample = "\n".join(s.text for s in extracted.segments)[: get_settings().max_text_length].strip()
    req_id = getattr(request.state, "request_id", "req_unknown")
    if not sample:
        return DetectResponse(
            request_id=req_id,
            language_code="und",
            language_name="No extractable text found",
            confidence=None,
            provider="local",
        )
    return await execute_detection(db, sample, req_id)


@router.post("/detect/image", response_model=DetectResponse)
async def detect_image_language(
    request: Request,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    rate_limiter.check(f"detect_img:{client_identifier(request)}", limit=30, window_seconds=60)
    _, path = save_upload_record(db, file, "image", ALLOWED_IMAGE_EXTENSIONS, ALLOWED_IMAGE_MIMES)
    db.commit()
    extraction = await extract_image_regions(path)
    sample = extraction.full_text[: get_settings().max_text_length].strip()
    req_id = getattr(request.state, "request_id", "req_unknown")
    if not sample:
        return DetectResponse(
            request_id=req_id,
            language_code="und",
            language_name="No readable text detected",
            confidence=None,
            provider=extraction.engine,
        )
    return await execute_detection(db, sample, req_id)


@router.post("/detect/audio", response_model=DetectResponse)
async def detect_audio_language(
    request: Request,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    rate_limiter.check(f"detect_audio:{client_identifier(request)}", limit=20, window_seconds=60)
    _, path = save_upload_record(db, file, "audio", ALLOWED_AUDIO_EXTENSIONS, ALLOWED_AUDIO_MIMES)
    db.commit()
    transcript, _, _ = await transcribe_audio_file(path, "auto")
    req_id = getattr(request.state, "request_id", "req_unknown")
    return await execute_detection(db, transcript[:600], req_id)


@router.post("/translate", response_model=TranslateResponse)
@router.post("/translate/text", response_model=TranslateResponse)
async def translate_text(
    payload: TranslateRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    settings = get_settings()
    rate_limiter.check(
        f"translate:{client_identifier(request)}",
        limit=settings.rate_limit_translate_per_minute,
        window_seconds=60,
    )
    req_id = getattr(request.state, "request_id", "req_unknown")
    return await execute_translation(db, payload, req_id)


@router.post("/translate/document", response_model=ProcessingJobResponse, status_code=201)
async def translate_document_alias(
    request: Request,
    file: UploadFile = File(...),
    source_language: str = Form(default="auto"),
    target_language: str = Form(...),
    db: Session = Depends(get_db),
):
    rate_limiter.check(f"doc:{client_identifier(request)}", limit=20, window_seconds=60)
    job = await process_document_job(db, file, source_language, target_language)
    return ProcessingJobResponse.model_validate(job)


@router.post("/translate/image")
async def translate_image_alias(
    request: Request,
    file: UploadFile = File(...),
    source_language: str = Form(default="auto"),
    target_language: str = Form(...),
    db: Session = Depends(get_db),
):
    rate_limiter.check(f"ocr:{client_identifier(request)}", limit=20, window_seconds=60)
    return await process_image_translation(db, file, source_language, target_language)


@router.post("/translate/audio")
async def translate_audio_alias(
    request: Request,
    file: UploadFile = File(...),
    source_language: str = Form(default="auto"),
    target_language: str = Form(...),
    db: Session = Depends(get_db),
):
    rate_limiter.check(f"audio:{client_identifier(request)}", limit=20, window_seconds=60)
    return await process_audio_translation(db, file, source_language, target_language)


@router.get("/translate/jobs/{job_id}", response_model=ProcessingJobResponse)
def get_translate_job(job_id: str, db: Session = Depends(get_db)):
    job = db.get(ProcessingJob, job_id)
    if not job:
        raise NotFoundError("Translation job not found.")
    return ProcessingJobResponse.model_validate(job)
