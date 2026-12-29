from __future__ import annotations

import html
import re
import unicodedata

# Matches URLs, email addresses, and inline code spans so normalization never mutates them
_PROTECTED_TOKEN_RE = re.compile(
    r"(`[^`\n]+`|https?://\S+|www\.\S+|[\w.+-]+@[\w-]+\.[\w.-]+)",
    re.IGNORECASE,
)

# C0 control chars except tab (\x09) and newline (\x0a), plus BOM (\ufeff) and zero-width chars
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufeff]")
_ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\u2060]")

# Non-breaking / exotic horizontal spaces -> normal ASCII space
_WEIRD_SPACES_RE = re.compile(r"[\u00a0\u1680\u2000-\u200a\u202f\u205f\u3000]")

# Hyphenated word wrap across a newline (e.g. "dimen-\nsions" -> "dimensions")
_HYPHEN_WRAP_RE = re.compile(r"([^\W\d_])-\n([^\W\d_])", re.UNICODE)

# Missing space after comma/semicolon/colon directly followed by a letter
# (Skips digits/slashes so 1,000 / 12:30 / http:// stay untouched)
_MISSING_SPACE_AFTER_PUNCT_RE = re.compile(r"([,;:])([^\W\d_\s])", re.UNICODE)

# 3+ fused PascalCase words typical of OCR/PDF dropped spaces (e.g. YourPersonalityTraitScores)
# Intentionally skips 2-word identifiers like JavaScript, TypeScript, FastAPI, AbayaAI, GitHub.
_FUSED_TITLECASE_RE = re.compile(r"\b(?:[A-Z][a-z]{1,}){3,}\b")
_CAMEL_BOUNDARY_RE = re.compile(r"([a-z])([A-Z])")

# Lowercase word (>=4 chars) directly fused to an ALL-CAPS acronym (>=3 chars)
# e.g. "abbreviatedOCEAN" -> "abbreviated OCEAN"
_LOWER_TO_ACRONYM_RE = re.compile(r"\b([a-z]{4,})([A-Z]{3,})\b")

# Lowercase word (>=3 chars) directly fused to a long capitalized word (>=6 chars total)
# typical of OCR/PDF dropped spaces (e.g. "andNeuroticism" -> "and Neuroticism").
# Avoids short camelCase/brand names like iPhone, iPad, macOS, youTube, gitHub, payPal,
# linkedIn, wordPress, powerPoint, whatsApp, and PascalCase terms like JavaScript/TypeScript.
_LOWER_TO_LONG_TITLE_RE = re.compile(r"\b([a-z]{3,})([A-Z][a-z]{5,})\b")

# List/bullet/table/heading markers that must stay on their own line
_STRUCTURAL_LINE_RE = re.compile(
    r"^\s*(?:[-*•▪◦‣–—]\s+|\d{1,3}[.)]\s+|#{1,6}\s+|\|)"
)

# Terminal sentence punctuation across Latin, CJK, Ethiopic, Devanagari, Arabic
_TERMINAL_PUNCT_RE = re.compile(r"[.!?。！？።।॥؟…][\"'”’)\]]*\s*$")
_CONTINUATION_PUNCT_RE = re.compile(r"[,;:،、–—-]\s*$")

# Duplicate comma+period MT artifact (e.g., "word, ." or "word، .")
_COMMA_PERIOD_ARTIFACT_RE = re.compile(r"([,;،؛])\s*[.。](?!\.)")

# Spaces immediately before punctuation that never want a leading space (universal)
_SPACE_BEFORE_UNIVERSAL_PUNCT_RE = re.compile(r"([ \t]+)([.,،。！？」』)\]])")
# Spaces before colon/semicolon/exclamation/question (skipped for French typography)
_SPACE_BEFORE_OPT_PUNCT_RE = re.compile(r"([ \t]+)([;:!?])")
# Space right after opening bracket/paren
_SPACE_AFTER_OPEN_BRACKET_RE = re.compile(r"([(\[（【])([ \t]+)")

# Doubled periods when source didn't contain ellipsis / double dots
_DOUBLE_DOT_RE = re.compile(r"(?<!\.)\.{2}(?!\.)")
# Doubled clause/sentence punctuation artifacts when not present in source
_DUP_PUNCT_RE = re.compile(r"([,;:])\1+")

# Markdown stripping patterns for TTS preparation
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)]+)\)")
_MD_HEADING_RE = re.compile(r"(?m)^\s{0,3}#{1,6}\s+")
_MD_EMPHASIS_RE = re.compile(r"(\*\*|__|\*|~~|`)")
_BARE_URL_RE = re.compile(r"(?:https?://|www\.)[^\s<>()]+?(?=[.,!?;:\"'”’)\]]*(?:\s|$))", re.IGNORECASE)

# Provider error / HTML / warning markers that must never pass as valid translations
_HTML_ERROR_DOC_RE = re.compile(r"^\s*(?:<!doctype\s+html|<html\b|<head\b|<body\b|<title\b)", re.IGNORECASE)
_PROVIDER_ERROR_MARKERS = (
    "MYMEMORY WARNING",
    "QUERY LENGTH LIMIT EXCEEDED",
    "INVALID LANGUAGE PAIR",
    "NO QUERY SPECIFIED",
    "PLEASE SELECT TWO DISTINCT LANGUAGES",
)
# Matches bracketed placeholder templates echoing the source text verbatim
# e.g. "[ترجمة المصطلح: Hello]" or "[Term translation: Hello]"
_BRACKET_SOURCE_ECHO_RE = re.compile(r"^\s*\[[^\[\]:]{2,60}:\s*(.+?)\s*\]\s*$", re.DOTALL)

# French language codes where narrow/space before : ; ! ? is standard typography
_FRENCH_CODES = {"fr", "fr-ca", "fr-fr", "fr-be", "fr-ch"}

# Sentence boundary splitter for long-chunk splitting across scripts
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?。！？።।؟])\s+")


def _protect_tokens(text: str) -> tuple[str, list[str]]:
    tokens: list[str] = []

    def _repl(match: re.Match[str]) -> str:
        idx = len(tokens)
        tokens.append(match.group(0))
        return f"\x00URL{idx}\x00"

    return _PROTECTED_TOKEN_RE.sub(_repl, text), tokens


def _restore_tokens(text: str, tokens: list[str]) -> str:
    for idx, val in enumerate(tokens):
        text = text.replace(f"\x00URL{idx}\x00", val)
    return text


def _split_fused_ocr_tokens(text: str) -> str:
    def _split_title(match: re.Match[str]) -> str:
        word = match.group(0)
        return _CAMEL_BOUNDARY_RE.sub(r"\1 \2", word)

    text = _FUSED_TITLECASE_RE.sub(_split_title, text)
    text = _LOWER_TO_ACRONYM_RE.sub(r"\1 \2", text)
    text = _LOWER_TO_LONG_TITLE_RE.sub(r"\1 \2", text)
    return text


def _starts_with_lowercase_or_paren(line: str) -> bool:
    stripped = line.lstrip()
    if not stripped:
        return False
    ch = stripped[0]
    return ch.islower() or ch in ("(", "[", "{")


def _unwrap_soft_line_breaks(text: str) -> str:
    """Rejoin mid-sentence wrapped lines while preserving paragraphs, headings, bullets, and tables."""
    paragraphs = re.split(r"\n{2,}", text)
    rebuilt_paragraphs: list[str] = []

    for para in paragraphs:
        lines = [ln.strip() for ln in para.split("\n") if ln.strip()]
        if len(lines) <= 1:
            if lines:
                rebuilt_paragraphs.append(lines[0])
            continue

        merged: list[str] = [lines[0]]
        for nxt in lines[1:]:
            prev = merged[-1]
            if _STRUCTURAL_LINE_RE.match(prev) or _STRUCTURAL_LINE_RE.match(nxt):
                merged.append(nxt)
            elif _CONTINUATION_PUNCT_RE.search(prev):
                merged[-1] = f"{prev} {nxt}"
            elif not _TERMINAL_PUNCT_RE.search(prev) and _starts_with_lowercase_or_paren(nxt):
                merged[-1] = f"{prev} {nxt}"
            else:
                merged.append(nxt)
        rebuilt_paragraphs.append("\n".join(merged))

    return "\n\n".join(rebuilt_paragraphs)


def normalize_source_text(
    text: str,
    *,
    unwrap_lines: bool = True,
    fix_ocr_spacing: bool = True,
) -> str:
    """Language-agnostic Unicode, whitespace, and line-wrap normalization before translation.

    Never performs language-specific word substitutions or alters URLs/emails.
    """
    if not text:
        return ""

    # Normalize Unicode composition (preserves diacritics, Ethiopic, Arabic, CJK, Devanagari)
    cleaned = unicodedata.normalize("NFC", text)
    cleaned = cleaned.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = _CONTROL_CHARS_RE.sub("", cleaned)
    cleaned = _WEIRD_SPACES_RE.sub(" ", cleaned)

    # Protect URLs and emails before punctuation/spacing cleanup
    cleaned, protected = _protect_tokens(cleaned)

    if unwrap_lines:
        cleaned = _HYPHEN_WRAP_RE.sub(r"\1\2", cleaned)

    if fix_ocr_spacing:
        cleaned = _MISSING_SPACE_AFTER_PUNCT_RE.sub(r"\1 \2", cleaned)
        cleaned = _split_fused_ocr_tokens(cleaned)

    # Collapse repeated horizontal spaces per line without touching line breaks
    cleaned = "\n".join(re.sub(r"[ \t]{2,}", " ", ln).strip() for ln in cleaned.split("\n"))
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)

    if unwrap_lines:
        cleaned = _unwrap_soft_line_breaks(cleaned)

    cleaned = _restore_tokens(cleaned, protected)
    return cleaned.strip()


def clean_translated_text(
    text: str,
    *,
    source_text: str = "",
    target_language: str = "",
) -> str:
    """Language-agnostic cleanup of machine-translation output formatting artifacts.

    Fixes stray HTML entities, spaces before punctuation, duplicate comma-period artifacts,
    and excess whitespace while preserving paragraph structure, RTL marks, and Unicode scripts.
    """
    if not text:
        return ""

    out = text
    # Decode HTML entities only if the source did not already contain literal entity syntax
    if "&" in out and not re.search(r"&(?:#\d+|#x[0-9a-fA-F]+|[a-zA-Z]+);", source_text):
        out = html.unescape(out)

    out = unicodedata.normalize("NFC", out)
    out = out.replace("\r\n", "\n").replace("\r", "\n")
    out = _CONTROL_CHARS_RE.sub("", out)

    is_french = (target_language or "").lower() in _FRENCH_CODES
    if not is_french:
        out = _WEIRD_SPACES_RE.sub(" ", out)

    # Protect URLs/emails/inline code before punctuation spacing cleanup
    out, protected = _protect_tokens(out)

    # Remove MT-inserted comma-period garbage (e.g., "ta'uu, ." -> "ta'uu,") unless source had it
    if not _COMMA_PERIOD_ARTIFACT_RE.search(source_text):
        out = _COMMA_PERIOD_ARTIFACT_RE.sub(r"\1", out)

    # Collapse accidental doubled punctuation (e.g. ",," / ";;") unless present in source
    if not _DUP_PUNCT_RE.search(source_text):
        out = _DUP_PUNCT_RE.sub(r"\1", out)

    # Restore space after comma/semicolon/colon directly followed by a letter (preserves 1,000 / 12:30)
    out = _MISSING_SPACE_AFTER_PUNCT_RE.sub(r"\1 \2", out)

    # Remove stray spaces before universal punctuation and inside parentheses
    out = _SPACE_BEFORE_UNIVERSAL_PUNCT_RE.sub(r"\2", out)
    out = _SPACE_AFTER_OPEN_BRACKET_RE.sub(r"\1", out)

    if not is_french:
        out = _SPACE_BEFORE_OPT_PUNCT_RE.sub(r"\2", out)

    # Fix accidental ".." if source did not contain ".." or "..."
    if ".." not in source_text and "…" not in source_text:
        out = _DOUBLE_DOT_RE.sub(".", out)

    out = _restore_tokens(out, protected)

    # Normalize horizontal whitespace per line while keeping intentional line/paragraph breaks
    out = "\n".join(re.sub(r"[ \t]{2,}", " ", ln).strip() for ln in out.split("\n"))
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out.strip()


def validate_translation_output(
    translated_text: str,
    *,
    source_text: str = "",
) -> str | None:
    """Return an error reason if a provider response is empty, HTML, a warning, or a placeholder echo.

    Completely language-agnostic: never rejects legitimate loanwords, proper nouns, or short cognates.
    """
    if not isinstance(translated_text, str):
        return "Provider returned a non-text translation response."
    cleaned = translated_text.strip()
    if source_text.strip() and not cleaned:
        return "Provider returned an empty translation."
    if _HTML_ERROR_DOC_RE.match(cleaned):
        return "Provider returned an HTML error page instead of a translation."
    upper = cleaned.upper()
    for marker in _PROVIDER_ERROR_MARKERS:
        if marker in upper:
            return f"Provider returned an error message instead of a translation ({marker})."
    src_norm = " ".join((source_text or "").strip().split()).casefold()
    if src_norm:
        bracket_match = _BRACKET_SOURCE_ECHO_RE.match(cleaned)
        if bracket_match:
            inner = " ".join(bracket_match.group(1).split()).casefold()
            if inner == src_norm:
                return "Provider returned a placeholder template instead of a real translation."
    return None


def prepare_text_for_tts(text: str) -> str:
    """Clean text for natural multilingual speech synthesis without losing meaningful punctuation.

    Removes control characters, zero-width artifacts, markdown syntax, and raw URLs so TTS
    engines do not read formatting markers or spell out hyperlinks aloud.
    """
    if not text:
        return ""

    out = unicodedata.normalize("NFC", text)
    out = out.replace("\r\n", "\n").replace("\r", "\n")
    out = _CONTROL_CHARS_RE.sub("", out)
    out = _ZERO_WIDTH_RE.sub("", out)
    out = _WEIRD_SPACES_RE.sub(" ", out)

    # Convert markdown links to their readable label and drop bare URLs
    out = _MD_LINK_RE.sub(r"\1", out)
    out = _BARE_URL_RE.sub(" ", out)
    out = _MD_HEADING_RE.sub("", out)
    out = _MD_EMPHASIS_RE.sub("", out)

    # Replace bullet markers at start of lines with clean pauses
    out = re.sub(r"(?m)^\s*[-*•▪◦‣–—]\s+", "", out)
    # Collapse paragraph/line breaks into natural sentence-like pauses when punctuation is missing
    lines: list[str] = []
    for raw_ln in out.split("\n"):
        ln = re.sub(r"[ \t]{2,}", " ", raw_ln).strip()
        if not ln:
            continue
        lines.append(ln)

    out = " ".join(lines)
    out = re.sub(r"[ \t]{2,}", " ", out)
    return out.strip()


def split_preserving_separators(text: str, max_len: int = 1800) -> list[tuple[str, str]]:
    """Split long text into (leading_separator, chunk) pairs respecting paragraph, line, and sentence boundaries.

    Joining translated chunks with their exact leading separators preserves original structure 100%.
    """
    if len(text) <= max_len:
        return [("", text)]

    pieces: list[tuple[str, str]] = []
    paragraphs = re.split(r"(\n{2,})", text)
    current = ""
    pending_sep = ""

    def _flush() -> None:
        nonlocal current, pending_sep
        if current:
            pieces.append((pending_sep, current))
            current = ""
            pending_sep = ""

    def _push_with_sep(sep: str, content: str) -> None:
        nonlocal current, pending_sep
        if not content:
            return
        if not current:
            pending_sep = sep
            current = content
        elif len(current) + len(sep) + len(content) <= max_len:
            current = f"{current}{sep}{content}"
        else:
            _flush()
            pending_sep = sep
            current = content

    next_sep = ""
    for part in paragraphs:
        if not part:
            continue
        if re.fullmatch(r"\n{2,}", part):
            next_sep = part
            continue

        if len(part) <= max_len:
            _push_with_sep(next_sep, part)
            next_sep = ""
            continue

        # Paragraph exceeds max_len -> split on single newlines
        lines = part.split("\n")
        for l_idx, line in enumerate(lines):
            l_sep = next_sep if l_idx == 0 else "\n"
            if len(line) <= max_len:
                _push_with_sep(l_sep, line)
            else:
                # Line exceeds max_len -> split on sentence boundaries
                sentences = _SENTENCE_SPLIT_RE.split(line)
                for s_idx, sent in enumerate(sentences):
                    s_sep = l_sep if s_idx == 0 else " "
                    if len(sent) <= max_len:
                        _push_with_sep(s_sep, sent)
                    else:
                        # Hard fallback: split on whitespace within oversized sentence
                        rem = sent
                        first_sub = True
                        while len(rem) > max_len:
                            cut = rem.rfind(" ", 0, max_len)
                            if cut <= 0:
                                cut = max_len
                            _push_with_sep(s_sep if first_sub else " ", rem[:cut].rstrip())
                            rem = rem[cut:].lstrip()
                            first_sub = False
                        if rem:
                            _push_with_sep(s_sep if first_sub else " ", rem)
        next_sep = ""

    _flush()
    return pieces or [("", text)]
