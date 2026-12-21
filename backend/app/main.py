from __future__ import annotations

import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import func, inspect, select, text

from app.api.routes import (
    documents,
    images,
    languages,
    speech,
    translation,
)
from app.core.config import get_settings
from app.core.exceptions import AppError
from app.core.logging import configure_logging
from app.database.base import Base
from app.database.connection import SessionLocal, engine
from app.database.models import Language, TranslationProvider
from app.database.seed import seed_database

settings = get_settings()
configure_logging(debug=settings.debug)
logger = logging.getLogger(__name__)


def _reconcile_legacy_sqlite_schema() -> None:
    """Drop removed legacy columns/tables when upgrading an older local SQLite DB in place."""
    if not settings.database_url.startswith("sqlite"):
        return
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    if "translation_requests" in existing_tables:
        tr_cols = {c["name"] for c in inspector.get_columns("translation_requests")}
        if "content_stored" in tr_cols or "user_id" in tr_cols:
            logger.info("Legacy translation_requests schema detected; rebuilding clean table.")
            with engine.begin() as conn:
                conn.execute(text("PRAGMA foreign_keys=OFF"))
                for legacy_tbl in (
                    "translation_results",
                    "translation_history",
                    "glossary_entries",
                    "glossaries",
                    "favorite_languages",
                    "feedback",
                    "audit_events",
                    "user_preferences",
                    "user_tokens",
                    "users",
                    "roles",
                    "system_config",
                    "translation_requests",
                    "processing_jobs",
                    "uploaded_files",
                ):
                    if legacy_tbl in existing_tables:
                        conn.execute(text(f"DROP TABLE IF EXISTS {legacy_tbl}"))
                conn.execute(text("PRAGMA foreign_keys=ON"))


@asynccontextmanager
async def lifespan(_app: FastAPI):
    _reconcile_legacy_sqlite_schema()
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        counts = seed_database(db)
        logger.info(f"Database initialized & seeded: {counts}")
    finally:
        db.close()
    yield


app = FastAPI(
    title=settings.app_name,
    version="2.0.0",
    description=(
        "Provider-independent Four-Mode Global Multilingual Translation Platform API "
        "(Text, Document, Image/OCR, Audio) with a dynamic 190+ language catalogue."
    ),
    openapi_url=f"{settings.api_v1_prefix}/openapi.json",
    docs_url=f"{settings.api_v1_prefix}/docs",
    redoc_url=f"{settings.api_v1_prefix}/redoc",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID"],
)


@app.middleware("http")
async def request_context_and_security_headers(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID") or f"req_{uuid.uuid4().hex[:16]}"
    request.state.request_id = request_id
    start = time.monotonic()
    response = await call_next(request)
    latency_ms = int((time.monotonic() - start) * 1000)

    response.headers["X-Request-ID"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"

    logger.info(
        "http_request",
        extra={
            "request_id": request_id,
            "method": request.method,
            "path": request.url.path,
            "status_code": response.status_code,
            "latency_ms": latency_ms,
        },
    )
    return response


@app.exception_handler(AppError)
async def app_error_handler(request: Request, exc: AppError):
    req_id = getattr(request.state, "request_id", None)
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": {
                "code": exc.code,
                "message": exc.message,
                "request_id": req_id,
                "details": exc.details,
            }
        },
    )


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    req_id = getattr(request.state, "request_id", None)
    errors = [
        {"field": ".".join(str(p) for p in e.get("loc", [])), "message": e.get("msg", "")}
        for e in exc.errors()
    ]
    return JSONResponse(
        status_code=422,
        content={
            "error": {
                "code": "REQUEST_VALIDATION_ERROR",
                "message": "Please check your request fields and try again.",
                "request_id": req_id,
                "details": {"errors": errors},
            }
        },
    )


@app.exception_handler(Exception)
async def generic_error_handler(request: Request, exc: Exception):
    req_id = getattr(request.state, "request_id", None)
    logger.exception("Unhandled server error", extra={"request_id": req_id})
    return JSONResponse(
        status_code=500,
        content={
            "error": {
                "code": "INTERNAL_SERVER_ERROR",
                "message": "An unexpected error occurred. Please retry or contact support with the request ID.",
                "request_id": req_id,
                "details": {},
            }
        },
    )


prefix = settings.api_v1_prefix


@app.get(f"{prefix}/health", tags=["Health"])
def health_check():
    db = SessionLocal()
    try:
        lang_count = db.scalar(select(func.count(Language.id))) or 0
        enabled_providers = db.scalars(
            select(TranslationProvider.slug).where(TranslationProvider.is_enabled == True)  # noqa: E712
        ).all()
        db_ok = True
    except Exception:
        lang_count = 0
        enabled_providers = []
        db_ok = False
    finally:
        db.close()

    return {
        "status": "ok" if db_ok else "degraded",
        "version": "2.0.0",
        "database": "connected" if db_ok else "error",
        "catalogue_languages": lang_count,
        "enabled_providers": list(enabled_providers),
        "live_translation_ready": len(enabled_providers) > 0,
        "modes": ["text", "document", "image", "audio"],
    }


app.include_router(languages.router, prefix=prefix)
app.include_router(translation.router, prefix=prefix)
app.include_router(documents.router, prefix=prefix)
app.include_router(images.router, prefix=prefix)
app.include_router(speech.router, prefix=prefix)
