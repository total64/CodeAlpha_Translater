from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.rate_limit import client_identifier, rate_limiter
from app.database.connection import get_db
from app.services.ocr_service import get_image_file, process_image_translation

router = APIRouter(prefix="/images", tags=["Images & OCR"])


@router.post("/translate")
async def translate_image(
    request: Request,
    file: UploadFile = File(...),
    source_language: str = Form(default="auto"),
    target_language: str = Form(...),
    db: Session = Depends(get_db),
):
    rate_limiter.check(f"ocr:{client_identifier(request)}", limit=20, window_seconds=60)
    return await process_image_translation(db, file, source_language, target_language)


@router.get("/files/{file_id}")
def serve_image_file(file_id: str, download: bool = False, db: Session = Depends(get_db)):
    rec, path = get_image_file(db, file_id)
    if download:
        return FileResponse(path=str(path), filename=rec.original_filename, media_type=rec.content_type)
    return FileResponse(path=str(path), media_type=rec.content_type)
