from __future__ import annotations

from celery import Celery

from app.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "global_translator",
    broker=settings.celery_broker_url or "redis://localhost:6379/1",
    backend=settings.celery_result_backend or "redis://localhost:6379/2",
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
)


@celery_app.task(name="cleanup_expired_uploads")
def cleanup_expired_uploads_task() -> dict:
    from app.database.connection import SessionLocal
    from app.services.document_service import delete_expired_uploads

    db = SessionLocal()
    try:
        removed = delete_expired_uploads(db)
        return {"expired_files_removed": removed}
    finally:
        db.close()
