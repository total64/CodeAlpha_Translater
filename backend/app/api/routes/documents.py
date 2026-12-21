from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.core.rate_limit import client_identifier, rate_limiter
from app.database.connection import get_db
from app.database.models import ProcessingJob
from app.schemas.schemas import ProcessingJobResponse
from app.services.document_service import (
    cancel_or_delete_job,
    get_job_output_file,
    process_document_job,
)

router = APIRouter(prefix="/documents", tags=["Documents"])


@router.post("/translate", response_model=ProcessingJobResponse, status_code=201)
async def translate_document(
    request: Request,
    file: UploadFile = File(...),
    source_language: str = Form(default="auto"),
    target_language: str = Form(...),
    db: Session = Depends(get_db),
):
    rate_limiter.check(f"doc:{client_identifier(request)}", limit=20, window_seconds=60)
    job = await process_document_job(db, file, source_language, target_language)
    return ProcessingJobResponse.model_validate(job)


@router.get("/jobs/{job_id}", response_model=ProcessingJobResponse)
def get_document_job(job_id: str, db: Session = Depends(get_db)):
    job = db.get(ProcessingJob, job_id)
    if not job:
        raise NotFoundError("Document job not found.")
    return ProcessingJobResponse.model_validate(job)


@router.get("/jobs/{job_id}/download")
def download_document_job(job_id: str, db: Session = Depends(get_db)):
    rec, path = get_job_output_file(db, job_id)
    return FileResponse(path=str(path), filename=rec.original_filename, media_type=rec.content_type)


@router.get("/jobs/{job_id}/download/{fmt}")
def download_document_job_format(job_id: str, fmt: str, db: Session = Depends(get_db)):
    rec, path = get_job_output_file(db, job_id, fmt=fmt)
    return FileResponse(path=str(path), filename=rec.original_filename, media_type=rec.content_type)


@router.delete("/jobs/{job_id}")
def cancel_document_job(job_id: str, db: Session = Depends(get_db)):
    return cancel_or_delete_job(db, job_id)
