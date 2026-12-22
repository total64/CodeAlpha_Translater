from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional
from xml.sax.saxutils import escape

from fastapi import UploadFile
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import AppError, NotFoundError, ValidationAppError
from app.database.models import ProcessingJob, UploadedFile
from app.services.provider_router import provider_router
from app.utils.text_processing import normalize_source_text

ALLOWED_DOC_EXTENSIONS = {".txt", ".pdf", ".docx"}
ALLOWED_DOC_MIMES = {
    "text/plain",
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/octet-stream",
}


@dataclass
class DocumentSegment:
    kind: str  # heading | paragraph | table_row
    text: str
    level: int = 0


@dataclass
class ExtractedDocument:
    segments: list[DocumentSegment] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    formatting_preserved: bool = False
    page_count: Optional[int] = None
    table_count: int = 0


def save_upload_record(
    db: Session,
    upload: UploadFile,
    purpose: str,
    allowed_exts: set[str],
    allowed_mimes: Optional[set[str]] = None,
) -> tuple[UploadedFile, Path]:
    settings = get_settings()
    orig_name = Path(upload.filename or "file").name
    ext = Path(orig_name).suffix.lower()
    if ext not in allowed_exts:
        raise ValidationAppError(
            f"File type '{ext or 'unknown'}' is not supported. Allowed types: {', '.join(sorted(allowed_exts))}.",
            code="INVALID_FILE_TYPE",
        )
    if allowed_mimes and upload.content_type and upload.content_type not in allowed_mimes:
        raise ValidationAppError(
            f"MIME type '{upload.content_type}' is not permitted for {purpose} uploads.",
            code="INVALID_MIME_TYPE",
        )
    content = upload.file.read()
    if not content:
        raise ValidationAppError("Uploaded file is empty.", code="EMPTY_FILE")
    if len(content) > settings.max_upload_bytes:
        raise ValidationAppError(
            f"File exceeds the maximum allowed size of {settings.max_upload_size_mb} MB.",
            code="FILE_TOO_LARGE",
        )

    stored_name = f"{uuid.uuid4().hex}{ext}"
    dest = (settings.upload_path / stored_name).resolve()
    if settings.upload_path not in dest.parents:
        raise ValidationAppError("Invalid file destination path.", code="PATH_TRAVERSAL_BLOCKED")
    dest.write_bytes(content)

    expires_at = datetime.now(timezone.utc) + timedelta(hours=settings.upload_expiry_hours)
    rec = UploadedFile(
        original_filename=orig_name,
        stored_filename=stored_name,
        content_type=upload.content_type or "application/octet-stream",
        file_size_bytes=len(content),
        file_purpose=purpose,
        expires_at=expires_at,
    )
    db.add(rec)
    db.flush()
    return rec, dest


def extract_structured_document(path: Path) -> ExtractedDocument:
    """Extract structured headings, paragraphs, and tables from TXT, PDF, or DOCX."""
    ext = path.suffix.lower()
    result = ExtractedDocument()

    if ext == ".txt":
        raw = path.read_text(encoding="utf-8", errors="replace")
        for block in raw.replace("\r\n", "\n").split("\n\n"):
            cleaned = normalize_source_text(block, unwrap_lines=True, fix_ocr_spacing=True)
            if cleaned:
                result.segments.append(DocumentSegment(kind="paragraph", text=cleaned))
        result.formatting_preserved = True
        return result

    if ext == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        result.page_count = len(reader.pages)
        empty_pages = 0
        for idx, page in enumerate(reader.pages, start=1):
            text = (page.extract_text() or "").strip()
            if not text:
                empty_pages += 1
                continue
            normalized_page = normalize_source_text(text, unwrap_lines=True, fix_ocr_spacing=True)
            for block in normalized_page.split("\n\n"):
                cleaned = block.strip()
                if cleaned:
                    result.segments.append(DocumentSegment(kind="paragraph", text=cleaned))
        if empty_pages > 0:
            result.warnings.append(
                f"{empty_pages} of {result.page_count} PDF page(s) contained no extractable text (may be scanned images — use the Image/OCR mode for those pages)."
            )
        result.warnings.append(
            "PDF text structure is reconstructed into clean paragraphs. Embedded images, multi-column coordinates, and vector diagrams are not preserved in local PDF reconstruction."
        )
        return result

    if ext == ".docx":
        from docx import Document

        doc = Document(str(path))
        for p in doc.paragraphs:
            text = p.text.strip()
            if not text:
                continue
            style_name = (p.style.name or "").lower() if p.style else ""
            if style_name.startswith("heading"):
                try:
                    lvl = int(style_name.replace("heading", "").strip())
                except ValueError:
                    lvl = 1
                result.segments.append(DocumentSegment(kind="heading", text=text, level=max(1, min(lvl, 4))))
            elif style_name == "title":
                result.segments.append(DocumentSegment(kind="heading", text=text, level=1))
            else:
                result.segments.append(DocumentSegment(kind="paragraph", text=text))

        if doc.tables:
            result.table_count = len(doc.tables)
            for t_idx, table in enumerate(doc.tables, start=1):
                result.segments.append(DocumentSegment(kind="heading", text=f"Table {t_idx}", level=3))
                for row in table.rows:
                    row_text = " | ".join(cell.text.strip().replace("\n", " ") for cell in row.cells)
                    if row_text.strip(" |"):
                        result.segments.append(DocumentSegment(kind="table_row", text=row_text))
            result.warnings.append(
                f"{len(doc.tables)} table(s) extracted as structured rows ('|' delimited)."
            )
        result.formatting_preserved = True
        return result

    raise ValidationAppError(f"Unsupported document extension: {ext}", code="INVALID_FILE_TYPE")


def _register_output_file(
    db: Session, path: Path, original_name: str, content_type: str
) -> UploadedFile:
    settings = get_settings()
    expires_at = datetime.now(timezone.utc) + timedelta(hours=settings.upload_expiry_hours)
    rec = UploadedFile(
        original_filename=original_name,
        stored_filename=path.name,
        content_type=content_type,
        file_size_bytes=path.stat().st_size,
        file_purpose="output",
        expires_at=expires_at,
    )
    db.add(rec)
    db.flush()
    return rec


def _write_txt_output(stem: str, target_lang: str, translated_segments: list[DocumentSegment]) -> tuple[Path, str]:
    settings = get_settings()
    out_path = settings.upload_path / f"{uuid.uuid4().hex}.txt"
    lines: list[str] = []
    for seg in translated_segments:
        if seg.kind == "heading":
            lines.append(f"\n{'#' * max(1, seg.level)} {seg.text}\n")
        else:
            lines.append(seg.text)
    out_path.write_text("\n\n".join(l.strip() for l in lines if l.strip()), encoding="utf-8")
    return out_path, f"{stem}_{target_lang}.txt"


def _write_docx_output(stem: str, target_lang: str, translated_segments: list[DocumentSegment]) -> tuple[Path, str]:
    from docx import Document

    settings = get_settings()
    out_path = settings.upload_path / f"{uuid.uuid4().hex}.docx"
    doc = Document()
    for seg in translated_segments:
        if seg.kind == "heading":
            doc.add_heading(seg.text, level=max(1, min(seg.level or 1, 4)))
        elif seg.kind == "table_row":
            doc.add_paragraph(seg.text, style="List Bullet")
        else:
            doc.add_paragraph(seg.text)
    doc.save(str(out_path))
    return out_path, f"{stem}_{target_lang}.docx"


def _find_unicode_font() -> Optional[str]:
    """Locate a broad-script TrueType font installed on the host for PDF generation."""
    candidates = [
        r"C:\Windows\Fonts\arialuni.ttf",
        r"C:\Windows\Fonts\segoeui.ttf",
        r"C:\Windows\Fonts\arial.ttf",
        r"C:\Windows\Fonts\calibri.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    ]
    for c in candidates:
        if Path(c).exists():
            return c
    return None


def _write_pdf_output(stem: str, target_lang: str, translated_segments: list[DocumentSegment]) -> tuple[Path, str]:
    from reportlab.lib.pagesizes import LETTER
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import inch
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    settings = get_settings()
    out_path = settings.upload_path / f"{uuid.uuid4().hex}.pdf"

    font_name = "Helvetica"
    unicode_font = _find_unicode_font()
    if unicode_font:
        try:
            pdfmetrics.registerFont(TTFont("PlatformUnicode", unicode_font))
            font_name = "PlatformUnicode"
        except Exception:
            font_name = "Helvetica"

    styles = getSampleStyleSheet()
    body_style = ParagraphStyle(
        "TranslatedBody",
        parent=styles["Normal"],
        fontName=font_name,
        fontSize=10.5,
        leading=15,
        spaceAfter=8,
    )
    heading_style = ParagraphStyle(
        "TranslatedHeading",
        parent=styles["Heading2"],
        fontName=font_name,
        fontSize=13,
        leading=17,
        spaceBefore=10,
        spaceAfter=6,
    )

    story = []
    for seg in translated_segments:
        safe = escape(seg.text).replace("\n", "<br/>")
        if seg.kind == "heading":
            story.append(Paragraph(safe, heading_style))
        else:
            story.append(Paragraph(safe, body_style))
        story.append(Spacer(1, 0.05 * inch))

    if not story:
        story.append(Paragraph("(No text content)", body_style))

    pdf = SimpleDocTemplate(
        str(out_path),
        pagesize=LETTER,
        leftMargin=0.75 * inch,
        rightMargin=0.75 * inch,
        topMargin=0.75 * inch,
        bottomMargin=0.75 * inch,
        title=f"{stem} ({target_lang})",
    )
    pdf.build(story)
    return out_path, f"{stem}_{target_lang}.pdf"


def _group_segments_into_batches(segments: list[DocumentSegment], max_chars: int = 2800) -> list[list[int]]:
    """Group segment indices into translation batches without exceeding max_chars."""
    batches: list[list[int]] = []
    current: list[int] = []
    size = 0
    for idx, seg in enumerate(segments):
        seg_len = len(seg.text) + 12
        if current and size + seg_len > max_chars:
            batches.append(current)
            current = [idx]
            size = seg_len
        else:
            current.append(idx)
            size += seg_len
    if current:
        batches.append(current)
    return batches


async def process_document_job(
    db: Session,
    upload: UploadFile,
    source_language: str,
    target_language: str,
) -> ProcessingJob:
    settings = get_settings()
    in_file, in_path = save_upload_record(
        db, upload, "document", ALLOWED_DOC_EXTENSIONS, ALLOWED_DOC_MIMES
    )
    expires_at = datetime.now(timezone.utc) + timedelta(hours=settings.upload_expiry_hours)
    stem = Path(in_file.original_filename).stem

    job = ProcessingJob(
        job_type="document",
        status="processing",
        progress=10,
        source_language=source_language,
        target_language=target_language,
        input_file_id=in_file.id,
        expires_at=expires_at,
        result_metadata={
            "original_filename": in_file.original_filename,
            "file_size_bytes": in_file.file_size_bytes,
            "warnings": [],
        },
    )
    db.add(job)
    db.commit()

    try:
        extracted = extract_structured_document(in_path)
        if not extracted.segments:
            raise ValidationAppError(
                "No extractable text was found in this document. Scanned PDFs require OCR (use the Image mode).",
                code="NO_TEXT_EXTRACTED",
            )

        job.progress = 25
        db.commit()

        # Translate segments in order through the SINGLE shared translation engine
        # using sentinel-free batching (eliminates marker corruption/echoes across all languages)
        translated_segments: list[DocumentSegment] = []
        used_provider: Optional[str] = None
        detected_lang: Optional[str] = None

        batches = _group_segments_into_batches(extracted.segments, max_chars=2400)
        for b_idx, batch_indices in enumerate(batches):
            batch_texts = [extracted.segments[i].text for i in batch_indices]
            outputs = await provider_router.route_translate_batch(
                db=db,
                texts=batch_texts,
                target_language=target_language,
                source_language=source_language,
                feature="text",
            )
            for i, out in zip(batch_indices, outputs):
                seg = extracted.segments[i]
                translated_segments.append(
                    DocumentSegment(kind=seg.kind, text=out.translated_text, level=seg.level)
                )
                used_provider = used_provider or out.provider_slug
                detected_lang = detected_lang or out.detected_source_language
            job.progress = 25 + int(((b_idx + 1) / len(batches)) * 55)

        # Reconstruct downloadable outputs in TXT, DOCX, and PDF
        txt_path, txt_name = _write_txt_output(stem, target_language, translated_segments)
        txt_rec = _register_output_file(db, txt_path, txt_name, "text/plain; charset=utf-8")

        docx_path, docx_name = _write_docx_output(stem, target_language, translated_segments)
        docx_rec = _register_output_file(
            db,
            docx_path,
            docx_name,
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )

        pdf_rec: Optional[UploadedFile] = None
        try:
            pdf_path, pdf_name = _write_pdf_output(stem, target_language, translated_segments)
            pdf_rec = _register_output_file(db, pdf_path, pdf_name, "application/pdf")
        except Exception as pdf_exc:
            extracted.warnings.append(f"PDF export unavailable for this document: {pdf_exc}")

        # Primary output matches original format where available
        orig_ext = in_path.suffix.lower()
        primary_rec = docx_rec if orig_ext == ".docx" else (pdf_rec if (orig_ext == ".pdf" and pdf_rec) else txt_rec)

        segment_pairs = [
            {
                "kind": s.kind,
                "original": s.text,
                "translated": t.text,
            }
            for s, t in zip(extracted.segments[:80], translated_segments[:80])
        ]
        full_orig = "\n\n".join(s.text for s in extracted.segments)
        full_trans = "\n\n".join(t.text for t in translated_segments)

        downloads = {
            "txt": f"/api/v1/documents/jobs/{job.id}/download/txt",
            "docx": f"/api/v1/documents/jobs/{job.id}/download/docx",
        }
        if pdf_rec:
            downloads["pdf"] = f"/api/v1/documents/jobs/{job.id}/download/pdf"

        job.output_file_id = primary_rec.id
        job.provider_slug = used_provider
        job.detected_source_language = detected_lang
        job.formatting_preserved = extracted.formatting_preserved
        job.status = "completed"
        job.progress = 100
        job.result_metadata = {
            "original_filename": in_file.original_filename,
            "file_size_bytes": in_file.file_size_bytes,
            "page_count": extracted.page_count,
            "table_count": extracted.table_count,
            "segment_count": len(extracted.segments),
            "extracted_chars": len(full_orig),
            "translated_chars": len(full_trans),
            "preview_source": full_orig[:2000],
            "preview_translation": full_trans[:2000],
            "segments": segment_pairs,
            "warnings": extracted.warnings,
            "output_file_ids": {
                "txt": txt_rec.id,
                "docx": docx_rec.id,
                "pdf": pdf_rec.id if pdf_rec else None,
            },
            "output_filenames": {
                "txt": txt_name,
                "docx": docx_name,
                "pdf": pdf_rec.original_filename if pdf_rec else None,
            },
            "output_filename": primary_rec.original_filename,
            "download_url": f"/api/v1/documents/jobs/{job.id}/download",
            "downloads": downloads,
        }
        db.commit()
    except AppError as exc:
        job.status = "failed"
        job.error_code = exc.code
        job.error_message = exc.message
        db.commit()
    except Exception as exc:
        job.status = "failed"
        job.error_code = "DOCUMENT_PROCESSING_FAILED"
        job.error_message = str(exc)
        db.commit()

    db.refresh(job)
    return job


def get_job_output_file(
    db: Session, job_id: str, fmt: Optional[str] = None
) -> tuple[UploadedFile, Path]:
    settings = get_settings()
    job = db.get(ProcessingJob, job_id)
    if not job:
        raise NotFoundError("Processing job not found.")

    file_id = job.output_file_id
    if fmt:
        fmt_key = fmt.lower()
        file_id = (job.result_metadata or {}).get("output_file_ids", {}).get(fmt_key)
    if not file_id:
        raise NotFoundError(f"No '{fmt or 'default'}' translated output file is available for this job.")

    rec = db.get(UploadedFile, file_id)
    if not rec or rec.deleted_at is not None:
        raise NotFoundError("Output file has expired or been deleted.")
    path = settings.upload_path / rec.stored_filename
    if not path.exists():
        raise NotFoundError("Output file is missing from storage.")
    return rec, path


def cancel_or_delete_job(db: Session, job_id: str) -> dict:
    job = db.get(ProcessingJob, job_id)
    if not job:
        raise NotFoundError("Processing job not found.")
    job.status = "cancelled"
    job.error_message = "Job cancelled by user."
    db.commit()
    return {"id": job.id, "status": "cancelled"}


def delete_expired_uploads(db: Session) -> int:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    expired = (
        db.query(UploadedFile)
        .filter(UploadedFile.expires_at < now, UploadedFile.deleted_at.is_(None))
        .all()
    )
    count = 0
    for rec in expired:
        path = settings.upload_path / rec.stored_filename
        if path.exists():
            try:
                path.unlink()
            except OSError:
                pass
        rec.deleted_at = now
        count += 1
    db.commit()
    return count
