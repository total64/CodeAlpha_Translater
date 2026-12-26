from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.rate_limit import client_identifier, rate_limiter
from app.database.connection import get_db
from app.schemas.schemas import SpeechSynthesizeRequest
from app.services.document_service import save_upload_record
from app.services.speech_service import (
    ALLOWED_AUDIO_EXTENSIONS,
    ALLOWED_AUDIO_MIMES,
    configured_tts_engines,
    get_audio_file,
    get_tts_support,
    list_tts_voices,
    process_audio_translation,
    synthesize_speech_to_file,
    transcribe_audio_file,
)

router = APIRouter(prefix="/speech", tags=["Audio & Speech"])


@router.get("/status")
def speech_status():
    settings = get_settings()
    has_whisper = bool(settings.openai_audio_api_key)
    try:
        import speech_recognition  # noqa: F401
        has_sr = True
    except ImportError:
        has_sr = False
    tts_engines = configured_tts_engines()

    return {
        "stt_server_ready": has_whisper or has_sr,
        "stt_engines": [e for e, ok in [("openai_whisper", has_whisper), ("google_web_speech_wav", has_sr)] if ok],
        "tts_server_ready": bool(tts_engines),
        "tts_engine": tts_engines[0] if tts_engines else None,
        "tts_engines": tts_engines,
        "supported_audio_formats": sorted(ALLOWED_AUDIO_EXTENSIONS),
    }


@router.get("/voices")
async def get_voices(language: Optional[str] = Query(default=None)):
    return await list_tts_voices(language)


@router.get("/tts-support")
async def tts_support(language: str = Query(min_length=1)):
    """Check whether genuine native neural TTS is available for a language code."""
    return await get_tts_support(language)


@router.post("/transcribe")
async def transcribe_speech(
    request: Request,
    audio: UploadFile = File(...),
    language: str = Form(default="auto"),
    db: Session = Depends(get_db),
):
    rate_limiter.check(f"stt:{client_identifier(request)}", limit=20, window_seconds=60)
    rec, path = save_upload_record(db, audio, "audio", ALLOWED_AUDIO_EXTENSIONS, ALLOWED_AUDIO_MIMES)
    text, detected_lang, engine = await transcribe_audio_file(path, language)
    db.commit()
    return {
        "filename": rec.original_filename,
        "transcript": text,
        "detected_language": detected_lang,
        "engine": engine,
        "audio_url": f"/api/v1/speech/audio/{rec.id}",
    }


@router.post("/synthesize")
async def synthesize_speech(
    payload: SpeechSynthesizeRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    rate_limiter.check(f"tts:{client_identifier(request)}", limit=30, window_seconds=60)
    rec, path, voice = await synthesize_speech_to_file(db, payload.text, payload.language, voice=payload.voice)
    return FileResponse(
        path=str(path),
        filename=rec.original_filename,
        media_type="audio/mpeg",
        headers={"X-TTS-Voice": voice, "X-Audio-File-Id": rec.id},
    )


@router.post("/synthesize-url")
async def synthesize_speech_url(
    payload: SpeechSynthesizeRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    """Synthesize speech and return a JSON payload with playable & downloadable MP3 URL."""
    rate_limiter.check(f"tts:{client_identifier(request)}", limit=30, window_seconds=60)
    rec, _, voice = await synthesize_speech_to_file(db, payload.text, payload.language, voice=payload.voice)
    return {
        "file_id": rec.id,
        "voice": voice,
        "filename": rec.original_filename,
        "audio_url": f"/api/v1/speech/audio/{rec.id}",
        "download_url": f"/api/v1/speech/audio/{rec.id}?download=true",
    }


@router.post("/translate")
async def translate_audio(
    request: Request,
    file: UploadFile = File(...),
    source_language: str = Form(default="auto"),
    target_language: str = Form(...),
    db: Session = Depends(get_db),
):
    rate_limiter.check(f"audio:{client_identifier(request)}", limit=20, window_seconds=60)
    return await process_audio_translation(db, file, source_language, target_language)


@router.get("/audio/{file_id}")
def serve_audio_file(file_id: str, download: bool = False, db: Session = Depends(get_db)):
    rec, path = get_audio_file(db, file_id)
    if download:
        return FileResponse(path=str(path), filename=rec.original_filename, media_type=rec.content_type)
    return FileResponse(path=str(path), media_type=rec.content_type)
