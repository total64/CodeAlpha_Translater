from __future__ import annotations

import html
import re
import time
from typing import Optional

import httpx

from app.core.config import get_settings
from app.core.exceptions import ProviderUnavailableError, UnsupportedCapabilityError, ValidationAppError
from app.providers.base import (
    BaseTranslationProvider,
    ProviderHealthResult,
    TranslationOutput,
)
from app.providers.http_utils import send_with_backoff
from app.services.language_codes import is_explicit_source, is_plausible_language_code
from app.utils.text_processing import split_preserving_separators, validate_translation_output

_ENDPOINT = "https://api.mymemory.translated.net/get"
_REGIONAL = {
    "zh-hans": "zh-CN",
    "zh-hant": "zh-TW",
    "zh-cn": "zh-CN",
    "zh-tw": "zh-TW",
    "pt-br": "pt-BR",
    "pt-pt": "pt-PT",
}
_PRIMARY_RE = re.compile(r"^[a-z]{2,3}$")
_UNRELIABLE_LANGUAGE_PAIRS = {("en", "om")}
_MIN_MATCH_SCORE = 0.75
_CJK_CODES = {"zh-cn", "zh-tw", "zh", "ja", "ko", "yue"}


def _is_machine_translation_match(item: dict) -> bool:
    return (
        str(item.get("created-by") or "").strip().casefold() == "mt!"
        and "machine translation" in str(item.get("reference") or "").casefold()
    )


def _machine_match_confidence(item: dict) -> float:
    score = item.get("match")
    return float(score) if isinstance(score, (int, float)) else 0.0


def _split_mymemory_text(text: str) -> list[tuple[str, str]]:
    pieces = split_preserving_separators(text, max_len=450)
    result: list[tuple[str, str]] = []
    for separator, piece in pieces:
        if len(piece.encode("utf-8")) <= 500:
            result.append((separator, piece))
            continue

        max_characters = 500 // max(len(char.encode("utf-8")) for char in piece)
        subpieces = split_preserving_separators(piece, max_len=max_characters)
        for index, (sub_separator, subpiece) in enumerate(subpieces):
            result.append(
                (separator + sub_separator if index == 0 else sub_separator, subpiece)
            )
    return result


def to_mymemory_code(code: Optional[str], *, role: str) -> str:
    """Map a catalogue code to a MyMemory langpair token, or refuse auto/empty/invalid values."""
    error_code = "SOURCE_LANGUAGE_REQUIRED" if role == "source" else "UNSUPPORTED_LANGUAGE"
    label = "source" if role == "source" else "target"
    if not is_explicit_source(code):
        raise ValidationAppError(
            "MyMemory requires an explicit source language. Select the source language and try again.",
            code="SOURCE_LANGUAGE_REQUIRED",
        )
    assert code is not None
    raw = code.strip().replace("_", "-")
    if not is_plausible_language_code(raw):
        raise ValidationAppError(
            f"MyMemory cannot use {label} language '{code}'. Select a supported language.",
            code=error_code,
        )
    mapped = _REGIONAL.get(raw.lower())
    if mapped:
        return mapped
    parts = raw.split("-")
    primary = parts[0].lower()
    if not _PRIMARY_RE.match(primary):
        raise ValidationAppError(
            f"MyMemory cannot use {label} language '{code}'. Select a supported language.",
            code=error_code,
        )
    if len(parts) == 1:
        return primary
    region = parts[1]
    if len(region) == 2 and region.isalpha():
        return primary
    raise ValidationAppError(
        f"MyMemory does not accept {label} language '{code}'. Select a base language or another provider.",
        code=error_code,
    )


class MyMemoryAdapter(BaseTranslationProvider):
    """Optional public testing adapter. Clearly warns against sending sensitive data."""

    slug = "mymemory"
    name = "MyMemory Public API"
    supported_features = ["text"]
    requires_explicit_source = True

    def __init__(self) -> None:
        self.settings = get_settings()

    def is_configured(self) -> bool:
        return bool(self.settings.mymemory_enabled)

    async def translate(
        self,
        text: str,
        target_language: str,
        source_language: Optional[str] = None,
    ) -> TranslationOutput:
        source_code = to_mymemory_code(source_language, role="source")
        target_code = to_mymemory_code(target_language, role="target")
        if source_code.lower() == target_code.lower():
            return TranslationOutput(
                translated_text=text,
                provider_slug=self.slug,
                detected_source_language=source_language,
                quality_notice="Source and target languages match for MyMemory, so the text was left unchanged.",
            )
        if len(text.encode("utf-8")) > 500:
            translated_parts: list[str] = []
            used_machine_translation = False
            for separator, piece in _split_mymemory_text(text):
                output = await self.translate(piece, target_language, source_language)
                translated_parts.append(f"{separator}{output.translated_text}")
                used_machine_translation |= bool(
                    output.quality_notice
                    and output.quality_notice.startswith("Machine-generated fallback")
                )
            return TranslationOutput(
                translated_text="".join(translated_parts),
                provider_slug=self.slug,
                detected_source_language=source_language,
                quality_notice=(
                    "Some sections use machine-generated fallback via the public MyMemory API; "
                    "check the result for accuracy. Do not submit sensitive content."
                    if used_machine_translation
                    else "Translated via the MyMemory public testing API using human-reviewed matches only. "
                    "Do not submit sensitive content."
                ),
            )
        params: dict[str, str] = {
            "q": text,
            "langpair": f"{source_code}|{target_code}",
            "mt": "1" if self.settings.mymemory_machine_translation_enabled else "0",
        }
        if self.settings.mymemory_email:
            params["de"] = self.settings.mymemory_email
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await send_with_backoff(
                client,
                "GET",
                _ENDPOINT,
                provider=self.name,
                params=params,
            )
        if resp.status_code != 200:
            raise ProviderUnavailableError(
                f"MyMemory returned HTTP {resp.status_code}.",
                details={"status_code": resp.status_code, "provider": self.slug},
            )
        try:
            body = resp.json()
        except ValueError as exc:
            raise ProviderUnavailableError(
                "MyMemory returned an unreadable response.",
                details={"provider": self.slug, "failure_kind": "invalid_response"},
            ) from exc
        response_data = body.get("responseData") or {}
        translated = response_data.get("translatedText") or ""
        status_code = body.get("responseStatus")
        warning = "MYMEMORY WARNING" in translated.upper() 
        if status_code in (429, "429") or warning:
            raise ProviderUnavailableError(
                "MyMemory is temporarily rate-limited. Wait and try again, or configure another translation provider.",
                code="PROVIDER_RATE_LIMITED",
                details={"provider": self.slug, "status_code": 429, "failure_kind": "rate_limit"},
            )
        selected_translation = " ".join(html.unescape(translated).split()).casefold()
        raw_matches = body.get("matches") or []
        if not isinstance(raw_matches, list) or any(not isinstance(item, dict) for item in raw_matches):
            raise ProviderUnavailableError(
                "MyMemory returned invalid translation-match metadata.",
                details={"provider": self.slug, "failure_kind": "invalid_response"},
            )
        selected_matches = [
            item
            for item in raw_matches
            if " ".join(html.unescape(str(item.get("translation") or "")).split()).casefold()
            == selected_translation
        ]
        machine_generated = bool(selected_matches) and all(
            _is_machine_translation_match(item) for item in selected_matches
        )
        selected_match_score = response_data.get("match")
        selected_score_is_low = (
            isinstance(selected_match_score, (int, float))
            and float(selected_match_score) < _MIN_MATCH_SCORE
        )
        if self.settings.mymemory_machine_translation_enabled and (
            (source_code, target_code) in _UNRELIABLE_LANGUAGE_PAIRS
            or not translated.strip()
            or selected_score_is_low
        ):
            machine_matches = [
                item
                for item in raw_matches
                if _is_machine_translation_match(item)
                and isinstance(item.get("translation"), str)
                and item["translation"].strip()
            ]
            if machine_matches:
                machine_match = max(
                    machine_matches,
                    key=_machine_match_confidence,
                )
                translated = machine_match["translation"]
                selected_matches = [machine_match]
                machine_generated = True
        if (source_code, target_code) in _UNRELIABLE_LANGUAGE_PAIRS and not machine_generated:
            raise UnsupportedCapabilityError(
                "MyMemory does not have reliable English-to-Afaan Oromo translation-memory coverage. "
                "Only a clearly identified machine-generated result is allowed for this pair.",
                code="UNSUPPORTED_LANGUAGE_PAIR",
                details={
                    "provider": self.slug,
                    "source_language": source_code,
                    "target_language": target_code,
                    "failure_kind": "unreliable_pair_coverage",
                },
            )
        if machine_generated and not self.settings.mymemory_machine_translation_enabled:
            raise ProviderUnavailableError(
                "MyMemory returned only an unreviewed machine-generated match. "
                "Skipping this result to avoid returning a translation that may change the meaning.",
                code="PROVIDER_UNVERIFIED_TRANSLATION",
                details={
                    "provider": self.slug,
                    "failure_kind": "unreviewed_machine_translation",
                    "match_score": response_data.get("match"),
                },
            )
        if status_code in (200, "200") and not translated.strip():
            raise ProviderUnavailableError(
                "MyMemory has no translation available for this language pair.",
                code="PROVIDER_NO_REVIEWED_TRANSLATION",
                details={"provider": self.slug, "failure_kind": "no_reviewed_match"},
            )
        if status_code not in (200, "200") or not translated:
            details_text = str(body.get("responseDetails") or translated or "")
            if "INVALID" in details_text.upper() or "LANGPAIR" in details_text.upper():
                raise UnsupportedCapabilityError(
                    f"MyMemory does not support '{source_code}' to '{target_code}'.",
                    code="UNSUPPORTED_LANGUAGE_PAIR",
                    details={"provider": self.slug, "source_language": source_code, "target_language": target_code},
                )
            raise ProviderUnavailableError(
                details_text or "MyMemory could not translate this language pair.",
                details={"provider": self.slug, "status_code": status_code},
            )

        unescaped = html.unescape(translated).strip()
        output_error = validate_translation_output(unescaped, source_text=text)
        if output_error:
            raise ProviderUnavailableError(
                f"MyMemory result rejected: {output_error}",
                code="PROVIDER_UNVERIFIED_TRANSLATION",
                details={"provider": self.slug, "failure_kind": "invalid_response"},
            )

        match_score = response_data.get("match")
        if (
            not machine_generated
            and isinstance(match_score, (int, float))
            and float(match_score) < _MIN_MATCH_SCORE
        ):
            raise ProviderUnavailableError(
                f"MyMemory match confidence ({float(match_score):.2f}) is too low to trust without risking an unrelated translation.",
                code="PROVIDER_UNVERIFIED_TRANSLATION",
                details={
                    "provider": self.slug,
                    "failure_kind": "low_match_confidence",
                    "match_score": float(match_score),
                },
            )

        # Guard against unrelated sentence dumps for short word/phrase queries (e.g. "water" -> full sentence)
        src_words = len(text.split())
        out_words = len(unescaped.split())
        if target_code.lower() not in _CJK_CODES and 1 <= src_words <= 2 and out_words >= 6:
            raise ProviderUnavailableError(
                "MyMemory returned a disproportionately long segment for a short input; skipping to avoid unrelated memory matches.",
                code="PROVIDER_UNVERIFIED_TRANSLATION",
                details={"provider": self.slug, "failure_kind": "length_ratio_mismatch"},
            )

        return TranslationOutput(
            translated_text=unescaped,
            provider_slug=self.slug,
            detected_source_language=source_language,
            quality_notice=None,
        )

    async def health_check(self) -> ProviderHealthResult:
        if not self.is_configured():
            return ProviderHealthResult(healthy=False, status="unconfigured", message="MyMemory adapter disabled.")
        start = time.monotonic()
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                r = await client.get(_ENDPOINT, params={"q": "hello", "langpair": "en|es"})
            ms = int((time.monotonic() - start) * 1000)
            if r.status_code == 429:
                return ProviderHealthResult(
                    healthy=False,
                    status="degraded",
                    latency_ms=ms,
                    message="MyMemory is rate-limited.",
                )
            return ProviderHealthResult(
                healthy=r.status_code == 200,
                status="healthy" if r.status_code == 200 else "degraded",
                latency_ms=ms,
                message=None if r.status_code == 200 else f"HTTP {r.status_code}",
            )
        except Exception as exc:
            return ProviderHealthResult(healthy=False, status="offline", message=str(exc))
