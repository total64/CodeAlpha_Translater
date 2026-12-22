from __future__ import annotations

import base64
import textwrap
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import httpx
from fastapi import UploadFile
from PIL import Image, ImageDraw, ImageFont, ImageStat
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import AppError, NotFoundError, ProviderNotConfiguredError, ValidationAppError
from app.database.models import UploadedFile
from app.services.document_service import save_upload_record
from app.services.provider_router import provider_router
from app.utils.text_processing import normalize_source_text

ALLOWED_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
ALLOWED_IMAGE_MIMES = {"image/png", "image/jpeg", "image/webp", "application/octet-stream"}


@dataclass
class OcrRegion:
    text: str
    bbox: list[int]  # [x1, y1, x2, y2]
    confidence: Optional[float] = None
    translated_text: Optional[str] = None


@dataclass
class OcrExtraction:
    engine: str
    regions: list[OcrRegion] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def full_text(self) -> str:
        return "\n".join(r.text for r in self.regions if r.text.strip()).strip()


def _load_overlay_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        r"C:\Windows\Fonts\segoeui.ttf",
        r"C:\Windows\Fonts\arial.ttf",
        r"C:\Windows\Fonts\calibri.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    ]
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, max(10, size))
            except Exception:
                continue
    return ImageFont.load_default()


def _try_rapidocr(image_path: Path) -> Optional[OcrExtraction]:
    try:
        from rapidocr_onnxruntime import RapidOCR
    except ImportError:
        return None
    ocr = RapidOCR()
    results, _ = ocr(str(image_path))
    regions: list[OcrRegion] = []
    for item in results or []:
        quad, text, score = item[0], str(item[1]).strip(), float(item[2])
        if not text:
            continue
        xs = [int(p[0]) for p in quad]
        ys = [int(p[1]) for p in quad]
        regions.append(
            OcrRegion(
                text=text,
                bbox=[min(xs), min(ys), max(xs), max(ys)],
                confidence=round(score, 3),
            )
        )
    return OcrExtraction(engine="rapidocr", regions=regions)


def _try_tesseract(image_path: Path) -> Optional[OcrExtraction]:
    settings = get_settings()
    try:
        import pytesseract
        from pytesseract import Output
    except ImportError:
        return None
    if settings.tesseract_cmd:
        pytesseract.pytesseract.tesseract_cmd = settings.tesseract_cmd
    try:
        img = Image.open(image_path)
        data = pytesseract.image_to_data(img, output_type=Output.DICT)
    except pytesseract.TesseractNotFoundError:
        return None
    except Exception:
        return None

    # Group words into line-level bounding boxes
    lines: dict[tuple[int, int, int], list[tuple[str, int, int, int, int, float]]] = {}
    n = len(data.get("text", []))
    for i in range(n):
        txt = (data["text"][i] or "").strip()
        conf = float(data["conf"][i]) if str(data["conf"][i]).lstrip("-").isdigit() else -1.0
        if not txt or conf < 10:
            continue
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        x, y, w, h = data["left"][i], data["top"][i], data["width"][i], data["height"][i]
        lines.setdefault(key, []).append((txt, x, y, x + w, y + h, conf))

    regions: list[OcrRegion] = []
    for words in lines.values():
        text = " ".join(w[0] for w in words)
        x1 = min(w[1] for w in words)
        y1 = min(w[2] for w in words)
        x2 = max(w[3] for w in words)
        y2 = max(w[4] for w in words)
        avg_conf = sum(w[5] for w in words) / len(words) / 100.0
        regions.append(OcrRegion(text=text, bbox=[x1, y1, x2, y2], confidence=round(avg_conf, 3)))
    return OcrExtraction(engine="tesseract", regions=regions)


async def _try_google_vision(image_path: Path) -> Optional[OcrExtraction]:
    settings = get_settings()
    if not settings.google_vision_api_key:
        return None
    encoded = base64.b64encode(image_path.read_bytes()).decode("ascii")
    payload = {
        "requests": [
            {
                "image": {"content": encoded},
                "features": [{"type": "TEXT_DETECTION"}],
            }
        ]
    }
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.post(
            "https://vision.googleapis.com/v1/images:annotate",
            params={"key": settings.google_vision_api_key},
            json=payload,
        )
    if resp.status_code != 200:
        raise AppError("OCR_FAILED", f"Google Vision OCR returned HTTP {resp.status_code}.", status_code=502)
    annotations = resp.json().get("responses", [{}])[0].get("textAnnotations", [])
    regions: list[OcrRegion] = []
    for ann in annotations[1:]:
        verts = ann.get("boundingPoly", {}).get("vertices", [])
        xs = [int(v.get("x", 0)) for v in verts]
        ys = [int(v.get("y", 0)) for v in verts]
        if xs and ys:
            regions.append(
                OcrRegion(
                    text=ann.get("description", ""),
                    bbox=[min(xs), min(ys), max(xs), max(ys)],
                )
            )
    return OcrExtraction(engine="google_vision", regions=regions)


async def extract_image_regions(image_path: Path) -> OcrExtraction:
    """Run real OCR across available engines in priority order."""
    settings = get_settings()

    if settings.ocr_provider in ("auto", "google_vision") and settings.google_vision_api_key:
        res = await _try_google_vision(image_path)
        if res is not None:
            return res

    if settings.ocr_provider in ("auto", "rapidocr"):
        res = _try_rapidocr(image_path)
        if res is not None:
            return res

    if settings.ocr_provider in ("auto", "tesseract"):
        res = _try_tesseract(image_path)
        if res is not None:
            return res

    raise ProviderNotConfiguredError(
        "No OCR engine is available on this server. Install 'rapidocr-onnxruntime' or Tesseract OCR, "
        "or configure GOOGLE_VISION_API_KEY in backend environment variables."
    )


def _sample_region_colors(img: Image.Image, bbox: list[int]) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
    """Sample dominant edge brightness to pick clean fill and contrasting ink colors."""
    x1, y1, x2, y2 = bbox
    w, h = img.size
    crop = img.crop((max(0, x1), max(0, y1), min(w, max(x1 + 1, x2)), min(h, max(y1 + 1, y2)))).convert("RGB")
    stat = ImageStat.Stat(crop)
    bg = tuple(int(c) for c in stat.median)
    luminance = 0.299 * bg[0] + 0.587 * bg[1] + 0.114 * bg[2]
    fg = (18, 18, 22) if luminance >= 135 else (246, 243, 236)
    return bg, fg


def _fit_text_to_box(
    draw: ImageDraw.ImageDraw,
    text: str,
    box_w: int,
    box_h: int,
) -> tuple[str, ImageFont.FreeTypeFont | ImageFont.ImageFont]:
    """Choose the largest readable font size whose wrapped text fits inside [box_w, box_h]."""
    max_font = max(11, min(int(box_h * 0.72), 38))
    min_font = 10
    target_w = max(20, box_w - 4)
    target_h = max(14, box_h - 4)

    for size in range(max_font, min_font - 1, -2):
        font = _load_overlay_font(size)
        avg_char_w = max(5.0, size * 0.54)
        wrap_chars = max(6, int(target_w / avg_char_w))
        wrapped_lines: list[str] = []
        for para in text.split("\n"):
            wrapped_lines.extend(textwrap.wrap(para, width=wrap_chars) or [para])
        wrapped = "\n".join(wrapped_lines)
        try:
            tb = draw.multiline_textbbox((0, 0), wrapped, font=font, spacing=2)
            tw, th = tb[2] - tb[0], tb[3] - tb[1]
        except Exception:
            tw, th = target_w, target_h
        if tw <= target_w and th <= target_h:
            return wrapped, font

    fallback_font = _load_overlay_font(min_font)
    wrap_chars = max(6, int(target_w / 5.5))
    wrapped = "\n".join(
        line
        for para in text.split("\n")
        for line in (textwrap.wrap(para, width=wrap_chars) or [para])
    )
    return wrapped, fallback_font


def render_translated_image(
    db: Session,
    original_path: Path,
    original_name: str,
    regions: list[OcrRegion],
    target_language: str,
) -> tuple[UploadedFile, UploadedFile]:
    """Generate PNG and JPG translated-image overlays WITHOUT modifying the original file."""
    settings = get_settings()
    base = Image.open(original_path).convert("RGB")
    overlay = base.copy()
    draw = ImageDraw.Draw(overlay)

    for reg in regions:
        txt = (reg.translated_text or "").strip()
        if not txt:
            continue
        x1, y1, x2, y2 = reg.bbox
        box_w = max(24, x2 - x1)
        box_h = max(16, y2 - y1)
        bg, fg = _sample_region_colors(base, reg.bbox)

        # Slightly padded opaque rectangle over detected text region
        pad = 2
        draw.rectangle([max(0, x1 - pad), max(0, y1 - pad), x2 + pad, y2 + pad], fill=bg)

        wrapped, font = _fit_text_to_box(draw, txt, box_w, box_h)
        draw.multiline_text((x1 + 2, y1 + 2), wrapped, fill=fg, font=font, spacing=2)

    stem = Path(original_name).stem
    expires_at = datetime.now(timezone.utc) + timedelta(hours=settings.upload_expiry_hours)

    png_path = settings.upload_path / f"{uuid.uuid4().hex}.png"
    overlay.save(png_path, format="PNG")
    png_rec = UploadedFile(
        original_filename=f"{stem}_{target_language}.png",
        stored_filename=png_path.name,
        content_type="image/png",
        file_size_bytes=png_path.stat().st_size,
        file_purpose="output",
        expires_at=expires_at,
    )
    db.add(png_rec)

    jpg_path = settings.upload_path / f"{uuid.uuid4().hex}.jpg"
    overlay.save(jpg_path, format="JPEG", quality=92)
    jpg_rec = UploadedFile(
        original_filename=f"{stem}_{target_language}.jpg",
        stored_filename=jpg_path.name,
        content_type="image/jpeg",
        file_size_bytes=jpg_path.stat().st_size,
        file_purpose="output",
        expires_at=expires_at,
    )
    db.add(jpg_rec)
    db.flush()
    return png_rec, jpg_rec


def _region_height(r: OcrRegion) -> int:
    return max(1, r.bbox[3] - r.bbox[1])


def _group_ocr_regions_into_paragraphs(regions: list[OcrRegion]) -> list[OcrRegion]:
    """Merge vertically adjacent OCR visual lines into coherent logical paragraphs.

    Translating full sentences/paragraphs instead of isolated line fragments dramatically
    improves grammar and word order across all languages (especially SOV languages such as
    Afaan Oromo, Amharic, Japanese, Korean, Turkish, and Hindi).
    """
    if len(regions) <= 1:
        return [
            OcrRegion(
                text=normalize_source_text(r.text, unwrap_lines=True, fix_ocr_spacing=True) or r.text,
                bbox=list(r.bbox),
                confidence=r.confidence,
            )
            for r in regions
        ]

    # Sort top-to-bottom, left-to-right (reading order)
    ordered = sorted(regions, key=lambda r: (r.bbox[1], r.bbox[0]))

    groups: list[list[OcrRegion]] = [[ordered[0]]]
    for reg in ordered[1:]:
        placed = False
        reg_x1, reg_y1, reg_x2, reg_y2 = reg.bbox
        reg_h = _region_height(reg)
        reg_w = max(1, reg_x2 - reg_x1)

        # Prefer merging into the most recently created compatible group
        grp = groups[-1]
        prev = grp[-1]
        prev_x1, prev_y1, prev_x2, prev_y2 = prev.bbox
        prev_h = _region_height(prev)
        avg_h = (prev_h + reg_h) / 2.0

        # Same visual row (two horizontally adjacent fragments of one line)
        y_overlap = min(prev_y2, reg_y2) - max(prev_y1, reg_y1)
        x_gap = reg_x1 - prev_x2
        if y_overlap > avg_h * 0.45 and -avg_h <= x_gap <= avg_h * 2.5:
            grp.append(reg)
            placed = True
        else:
            # Next line down in the same paragraph block
            grp_x1 = min(item.bbox[0] for item in grp)
            grp_x2 = max(item.bbox[2] for item in grp)
            grp_y2 = max(item.bbox[3] for item in grp)
            v_gap = reg_y1 - grp_y2
            h_ratio = prev_h / reg_h if reg_h else 1.0
            horiz_overlap = min(grp_x2, reg_x2) - max(grp_x1, reg_x1)
            min_w = max(1, min(grp_x2 - grp_x1, reg_w))
            left_aligned = abs(reg_x1 - grp_x1) <= max(avg_h * 2.0, 28)

            prev_text = prev.text.strip()
            # Keep standalone heading-like lines separate from body text below them
            looks_like_heading_break = (
                len(grp) == 1
                and not prev_text.endswith((",", ";", ":", "-", "،", "、"))
                and prev_text[-1:] not in (".", "!", "?", "。", "！", "？", "።", "؟")
                and reg_text_starts_upper(reg.text)
                and (h_ratio > 1.25 or h_ratio < 0.8 or len(prev_text) < 42)
            )

            if (
                not looks_like_heading_break
                and -avg_h * 0.3 <= v_gap <= max(avg_h * 0.95, 12)
                and 0.6 <= h_ratio <= 1.65
                and (horiz_overlap >= min_w * 0.2 or left_aligned)
            ):
                grp.append(reg)
                placed = True

        if not placed:
            groups.append([reg])

    merged: list[OcrRegion] = []
    for grp in groups:
        # Order items within each group into reading lines (y-bucket then x)
        grp_sorted = sorted(grp, key=lambda r: (r.bbox[1], r.bbox[0]))
        lines: list[list[OcrRegion]] = [[grp_sorted[0]]]
        for item in grp_sorted[1:]:
            anchor = lines[-1][0]
            avg_h = (_region_height(anchor) + _region_height(item)) / 2.0
            if abs(item.bbox[1] - anchor.bbox[1]) <= avg_h * 0.5:
                lines[-1].append(item)
            else:
                lines.append([item])

        line_texts: list[str] = []
        for ln in lines:
            ln.sort(key=lambda r: r.bbox[0])
            line_texts.append(" ".join(item.text.strip() for item in ln if item.text.strip()))

        raw_block = "\n".join(line_texts)
        normalized = normalize_source_text(raw_block, unwrap_lines=True, fix_ocr_spacing=True) or raw_block

        x1 = min(item.bbox[0] for item in grp)
        y1 = min(item.bbox[1] for item in grp)
        x2 = max(item.bbox[2] for item in grp)
        y2 = max(item.bbox[3] for item in grp)
        confs = [item.confidence for item in grp if item.confidence is not None]
        avg_conf = round(sum(confs) / len(confs), 3) if confs else None

        merged.append(OcrRegion(text=normalized, bbox=[x1, y1, x2, y2], confidence=avg_conf))

    return merged


def reg_text_starts_upper(text: str) -> bool:
    s = (text or "").lstrip()
    return bool(s) and s[0].isupper()


async def process_image_translation(
    db: Session,
    upload: UploadFile,
    source_language: str,
    target_language: str,
) -> dict:
    in_file, in_path = save_upload_record(
        db, upload, "image", ALLOWED_IMAGE_EXTENSIONS, ALLOWED_IMAGE_MIMES
    )
    extraction = await extract_image_regions(in_path)

    if not extraction.regions:
        db.commit()
        return {
            "filename": in_file.original_filename,
            "ocr_engine": extraction.engine,
            "extracted_text": "",
            "translated_text": "",
            "regions": [],
            "detected_source_language": None,
            "target_language": target_language,
            "provider": None,
            "original_image_url": f"/api/v1/images/files/{in_file.id}",
            "translated_image_png_url": None,
            "translated_image_jpg_url": None,
            "warnings": ["OCR completed, but no readable text was detected in this image."],
        }

    # Merge visual OCR lines into logical paragraphs for full-sentence grammatical context
    paragraphs = _group_ocr_regions_into_paragraphs(extraction.regions)

    # Translate paragraphs independently with ZERO sentinel tokens (prevents marker corruption)
    outputs = await provider_router.route_translate_batch(
        db=db,
        texts=[p.text for p in paragraphs],
        target_language=target_language,
        source_language=source_language,
        feature="text",
    )

    for p, out in zip(paragraphs, outputs):
        p.translated_text = out.translated_text

    primary_out = outputs[0]
    detected_src = next(
        (o.detected_source_language for o in outputs if o.detected_source_language),
        primary_out.detected_source_language,
    )

    # Render translated-image overlay PNG & JPG (original image is NEVER overwritten)
    warnings = list(extraction.warnings)
    png_url: Optional[str] = None
    jpg_url: Optional[str] = None
    try:
        png_rec, jpg_rec = render_translated_image(
            db, in_path, in_file.original_filename, paragraphs, target_language
        )
        png_url = f"/api/v1/images/files/{png_rec.id}"
        jpg_url = f"/api/v1/images/files/{jpg_rec.id}"
    except Exception as render_exc:
        warnings.append(f"Translated image overlay could not be generated: {render_exc}")

    # Flag low-confidence OCR regions honestly
    low_conf = sum(1 for r in extraction.regions if r.confidence is not None and r.confidence < 0.65)
    if low_conf > 0:
        warnings.append(
            f"{low_conf} detected text region(s) had low OCR confidence (<65%). Please review the extracted text carefully."
        )

    db.commit()

    return {
        "filename": in_file.original_filename,
        "ocr_engine": extraction.engine,
        "extracted_text": "\n\n".join(p.text for p in paragraphs).strip(),
        "translated_text": "\n\n".join(p.translated_text or "" for p in paragraphs).strip(),
        "regions": [
            {
                "original": p.text,
                "translated": p.translated_text or "",
                "bbox": p.bbox,
                "confidence": p.confidence,
            }
            for p in paragraphs
        ],
        "detected_source_language": detected_src,
        "target_language": target_language,
        "provider": primary_out.provider_slug,
        "quality_notice": primary_out.quality_notice,
        "original_image_url": f"/api/v1/images/files/{in_file.id}",
        "translated_image_png_url": png_url,
        "translated_image_jpg_url": jpg_url,
        "warnings": warnings,
    }


def get_image_file(db: Session, file_id: str) -> tuple[UploadedFile, Path]:
    settings = get_settings()
    rec = db.get(UploadedFile, file_id)
    if not rec or rec.deleted_at is not None:
        raise NotFoundError("Image file not found or expired.")
    path = (settings.upload_path / rec.stored_filename).resolve()
    if settings.upload_path not in path.parents or not path.exists():
        raise NotFoundError("Image file is missing from storage.")
    return rec, path
