from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import (
    ProviderNotConfiguredError,
    ProviderUnavailableError,
    UnsupportedCapabilityError,
    ValidationAppError,
)
from app.database.models import (
    Language,
    LanguageDirectionCapability,
    ProviderLanguageCapability,
    TranslationProvider,
)
from app.providers.base import BaseTranslationProvider, DetectionOutput, TranslationOutput
from app.providers.registry import provider_registry
from app.services.language_codes import is_explicit_source, is_plausible_language_code
from app.services.local_language_detection import detect_language_locally
from app.services.provider_health import provider_health
from app.utils.text_processing import (
    clean_translated_text,
    normalize_source_text,
    validate_translation_output,
)

logger = logging.getLogger(__name__)
# Re-check cached unsupported pairs periodically so recovered providers are not locked out forever.
_UNSUPPORTED_CACHE_TTL_SECONDS = 3600.0


class ProviderRouter:
    """Routes translation and detection requests across enabled, verified provider adapters."""

    @staticmethod
    def _record_pair_capability(
        db: Session,
        provider_id: str,
        source_code: str,
        target_code: str,
        feature: str,
        is_supported: bool,
        quality_notes: str,
    ) -> None:
        if not is_explicit_source(source_code) or not is_explicit_source(target_code):
            return
        capability = db.scalar(
            select(LanguageDirectionCapability).where(
                LanguageDirectionCapability.provider_id == provider_id,
                LanguageDirectionCapability.source_code == source_code,
                LanguageDirectionCapability.target_code == target_code,
                LanguageDirectionCapability.feature == feature,
            )
        )
        if capability is None:
            capability = LanguageDirectionCapability(
                provider_id=provider_id,
                source_code=source_code,
                target_code=target_code,
                feature=feature,
            )
            db.add(capability)
        capability.is_supported = is_supported
        capability.is_verified = True
        capability.quality_notes = quality_notes
        capability.checked_at = datetime.now(timezone.utc)
        db.flush()

    @staticmethod
    def _cooling_down_details(
        providers: list[tuple[TranslationProvider, BaseTranslationProvider]],
    ) -> list[dict[str, int | str]]:
        return [
            {"provider": prov.slug, "retry_after_seconds": retry_after}
            for prov, _ in providers
            if (retry_after := provider_health.retry_after_seconds(prov.slug)) is not None
        ]

    @staticmethod
    def _provider_failure_details(
        failures: list[tuple[str, Exception]],
    ) -> tuple[str, list[dict[str, str]]]:
        details = [
            {
                "provider": slug,
                "code": str(getattr(exc, "code", type(exc).__name__)),
                "message": str(exc).strip() or type(exc).__name__,
            }
            for slug, exc in failures
        ]
        summary = "; ".join(f"{item['provider']}: {item['message']}" for item in details)
        return summary, details

    async def _source_for_provider(
        self,
        db: Session,
        text: str,
        source_code: str,
        adapter: BaseTranslationProvider,
    ) -> str:
        if not adapter.requires_explicit_source or is_explicit_source(source_code):
            return source_code

        detection = await self.route_detect(db, text)
        if not is_explicit_source(detection.language_code) or not is_plausible_language_code(
            detection.language_code
        ):
            raise ProviderUnavailableError(
                f"Could not determine an explicit source language for provider '{adapter.slug}'.",
                details={"provider": adapter.slug},
            )
        return detection.language_code

    def _ordered_enabled_adapters(
        self, db: Session, feature: str = "text", preferred_slug: Optional[str] = None
    ) -> list[tuple[TranslationProvider, BaseTranslationProvider]]:
        providers = db.scalars(
            select(TranslationProvider)
            .where(TranslationProvider.is_enabled == True)  # noqa: E712
            .order_by(TranslationProvider.priority.asc())
        ).all()

        result: list[tuple[TranslationProvider, BaseTranslationProvider]] = []
        for prov in providers:
            if feature not in (prov.supported_features or []):
                continue
            adapter = provider_registry.get(prov.slug)
            if adapter and adapter.is_configured():
                result.append((prov, adapter))

        if preferred_slug:
            result.sort(key=lambda pair: 0 if pair[0].slug == preferred_slug else 1)
        return result

    def _supports_direction(
        self,
        db: Session,
        provider_id: str,
        source_code: str,
        target_code: str,
        feature: str,
    ) -> bool:
        src_norm = (source_code or "auto").strip()
        tgt_norm = (target_code or "").strip()

        # Check explicit directional matrix first (case-insensitive)
        explicit = db.scalar(
            select(LanguageDirectionCapability).where(
                LanguageDirectionCapability.provider_id == provider_id,
                func.lower(LanguageDirectionCapability.source_code) == src_norm.lower(),
                func.lower(LanguageDirectionCapability.target_code) == tgt_norm.lower(),
                LanguageDirectionCapability.feature == feature,
            )
        )
        if explicit is not None:
            if explicit.is_supported and explicit.is_verified:
                return True
            if not explicit.is_supported and explicit.is_verified:
                checked_at = explicit.checked_at
                if checked_at is not None:
                    if checked_at.tzinfo is None:
                        checked_at = checked_at.replace(tzinfo=timezone.utc)
                    age = (datetime.now(timezone.utc) - checked_at).total_seconds()
                    if age > _UNSUPPORTED_CACHE_TTL_SECONDS:
                        return True
                return False

        # If the provider has NEVER been synced (0 capability rows), allow adapter to try live
        any_caps = db.scalar(
            select(ProviderLanguageCapability.id)
            .where(ProviderLanguageCapability.provider_id == provider_id)
            .limit(1)
        )
        if any_caps is None:
            return True

        # Otherwise check verified per-language capability records for this provider (case-insensitive)
        tgt_lang = db.scalar(select(Language).where(func.lower(Language.code) == tgt_norm.lower()))
        if not tgt_lang:
            return False
        tgt_cap = db.scalar(
            select(ProviderLanguageCapability).where(
                ProviderLanguageCapability.provider_id == provider_id,
                ProviderLanguageCapability.language_id == tgt_lang.id,
                ProviderLanguageCapability.feature == feature,
                ProviderLanguageCapability.supports_target == True,  # noqa: E712
                ProviderLanguageCapability.is_verified == True,  # noqa: E712
            )
        )
        if not is_explicit_source(src_norm):
            return tgt_cap is not None

        src_lang = db.scalar(select(Language).where(func.lower(Language.code) == src_norm.lower()))
        if not src_lang:
            return False
        src_cap = db.scalar(
            select(ProviderLanguageCapability).where(
                ProviderLanguageCapability.provider_id == provider_id,
                ProviderLanguageCapability.language_id == src_lang.id,
                ProviderLanguageCapability.feature == feature,
                ProviderLanguageCapability.supports_source == True,  # noqa: E712
                ProviderLanguageCapability.is_verified == True,  # noqa: E712
            )
        )
        return bool(src_cap and tgt_cap)

    @staticmethod
    def _should_cache_unsupported(exc: UnsupportedCapabilityError) -> bool:
        """Never permanently cache soft quality guards in the DB capability matrix."""
        failure_kind = (getattr(exc, "details", None) or {}).get("failure_kind")
        return failure_kind != "unreliable_pair_coverage"

    @staticmethod
    def _normalize_detected_source(detected: Optional[str], fallback_source: str) -> Optional[str]:
        if is_explicit_source(detected) and is_plausible_language_code(detected):
            return detected
        if is_explicit_source(fallback_source) and is_plausible_language_code(fallback_source):
            return fallback_source
        return None

    async def route_translate(
        self,
        db: Session,
        text: str,
        target_language: str,
        source_language: Optional[str] = "auto",
        feature: str = "text",
        preferred_provider: Optional[str] = None,
    ) -> TranslationOutput:
        candidates = self._ordered_enabled_adapters(db, feature=feature, preferred_slug=preferred_provider)
        if not candidates:
            raise ProviderNotConfiguredError(
                "No live translation provider is configured or enabled. "
                "Configure Google Cloud Translation, Azure AI Translator, DeepL, Amazon Translate, "
                "LibreTranslate, or MyMemory in backend environment variables to enable live translations.",
                details={
                    "available_adapters": [a.slug for a in provider_registry.all()],
                    "feature": feature,
                },
            )

        src = source_language or "auto"
        pair_eligible: list[tuple[TranslationProvider, BaseTranslationProvider]] = [
            (prov, adapter)
            for prov, adapter in candidates
            if self._supports_direction(db, prov.id, src, target_language, feature)
        ]

        if not pair_eligible:
            raise UnsupportedCapabilityError(
                f"The direction '{src}' -> '{target_language}' is not verified for feature '{feature}' "
                "by any currently enabled translation provider.",
                code="UNSUPPORTED_LANGUAGE_PAIR",
                details={"source_language": src, "target_language": target_language, "feature": feature},
            )
        cooling_down = self._cooling_down_details(pair_eligible)
        eligible = [
            pair
            for pair in pair_eligible
            if provider_health.is_available(pair[0].slug)
        ]
        if not eligible:
            retry_after = min(int(item["retry_after_seconds"]) for item in cooling_down)
            raise ProviderUnavailableError(
                f"All providers supporting '{src}' to '{target_language}' are temporarily cooling down. "
                f"Retry in {retry_after} seconds.",
                code="PROVIDERS_TEMPORARILY_UNAVAILABLE",
                details={
                    "source_language": src,
                    "target_language": target_language,
                    "retry_after_seconds": retry_after,
                    "cooling_down_providers": cooling_down,
                },
            )

        normalized_input = normalize_source_text(text, unwrap_lines=True, fix_ocr_spacing=True)
        if not normalized_input:
            normalized_input = text

        last_error: Optional[Exception] = None
        all_unsupported = True
        provider_failures: list[tuple[str, Exception]] = []
        pair_cooldowns: list[dict[str, int | str]] = []
        for prov, adapter in eligible:
            provider_source = src
            try:
                provider_source = await self._source_for_provider(
                    db, normalized_input, src, adapter
                )
                if provider_source != src and not self._supports_direction(
                    db, prov.id, provider_source, target_language, feature
                ):
                    continue
                pair_retry_after = provider_health.pair_retry_after_seconds(
                    prov.slug,
                    provider_source,
                    target_language,
                    feature,
                )
                if pair_retry_after is not None:
                    pair_cooldowns.append(
                        {
                            "provider": prov.slug,
                            "reason": "no_recent_match",
                            "retry_after_seconds": pair_retry_after,
                        }
                    )
                    continue
                out = await adapter.translate(
                    text=normalized_input,
                    target_language=target_language,
                    source_language=provider_source,
                )
                out.translated_text = clean_translated_text(
                    out.translated_text,
                    source_text=normalized_input,
                    target_language=target_language,
                )
                output_error = validate_translation_output(
                    out.translated_text, source_text=normalized_input
                )
                if output_error:
                    raise ProviderUnavailableError(
                        f"Provider '{prov.slug}' failed output validation: {output_error}",
                        details={"provider": prov.slug, "failure_kind": "invalid_response"},
                    )
                out.detected_source_language = self._normalize_detected_source(
                    out.detected_source_language, provider_source
                )
                effective_source = provider_source
                if not is_explicit_source(effective_source):
                    effective_source = out.detected_source_language or ""
                self._record_pair_capability(
                    db,
                    prov.id,
                    effective_source,
                    target_language,
                    feature,
                    True,
                    "Provider returned a non-empty translation for this pair.",
                )
                provider_health.note_success(prov.slug)
                return out
            except Exception as exc:
                last_error = exc
                provider_failures.append((prov.slug, exc))
                provider_health.note_failure(prov.slug, exc)
                if (
                    getattr(exc, "code", None) == "PROVIDER_NO_REVIEWED_TRANSLATION"
                    and is_explicit_source(provider_source)
                ):
                    provider_health.note_pair_no_result(
                        prov.slug,
                        provider_source,
                        target_language,
                        feature,
                    )
                if isinstance(exc, UnsupportedCapabilityError) and self._should_cache_unsupported(exc):
                    self._record_pair_capability(
                        db,
                        prov.id,
                        provider_source,
                        target_language,
                        feature,
                        False,
                        "Provider rejected this language pair as unsupported.",
                    )
                if not isinstance(exc, UnsupportedCapabilityError):
                    all_unsupported = False
                logger.warning(
                    "Provider translation attempt failed",
                    extra={"provider": prov.slug, "error_code": getattr(exc, "code", type(exc).__name__)},
                )
                continue

        if last_error and all_unsupported and not cooling_down and not pair_cooldowns and isinstance(last_error, UnsupportedCapabilityError):
            raise last_error
        if cooling_down and all_unsupported:
            retry_after = min(int(item["retry_after_seconds"]) for item in cooling_down)
            failure_summary, failure_details = self._provider_failure_details(provider_failures)
            raise ProviderUnavailableError(
                f"Supporting providers for '{src}' to '{target_language}' are temporarily cooling down. "
                f"Retry in {retry_after} seconds.",
                code="PROVIDERS_TEMPORARILY_UNAVAILABLE",
                details={
                    "source_language": src,
                    "target_language": target_language,
                    "retry_after_seconds": retry_after,
                    "cooling_down_providers": cooling_down,
                    "provider_failures": failure_details,
                    "pair_cooldown_providers": pair_cooldowns,
                },
            )
        if last_error:
            failure_summary, failure_details = self._provider_failure_details(provider_failures)
            cooling_down = self._cooling_down_details(pair_eligible)
            raise ProviderUnavailableError(
                f"All eligible providers failed to translate this request. Provider failures: {failure_summary}",
                details={
                    "attempted_providers": [p.slug for p, _ in eligible],
                    "provider_failures": failure_details,
                    "cooling_down_providers": cooling_down,
                    "pair_cooldown_providers": pair_cooldowns,
                },
            )
        if pair_cooldowns:
            retry_after = min(int(item["retry_after_seconds"]) for item in pair_cooldowns)
            raise ProviderUnavailableError(
                f"No recent translation-memory match is available for this pair. Retry in {retry_after} seconds "
                "or configure another provider.",
                code="PROVIDERS_TEMPORARILY_UNAVAILABLE",
                details={
                    "source_language": src,
                    "target_language": target_language,
                    "retry_after_seconds": retry_after,
                    "pair_cooldown_providers": pair_cooldowns,
                },
            )
        raise ProviderUnavailableError("Translation failed.")

    async def route_translate_batch(
        self,
        db: Session,
        texts: list[str],
        target_language: str,
        source_language: Optional[str] = "auto",
        feature: str = "text",
        preferred_provider: Optional[str] = None,
    ) -> list[TranslationOutput]:
        """Translate multiple independent segments with 1:1 alignment and zero sentinel markers."""
        if not texts:
            return []

        candidates = self._ordered_enabled_adapters(db, feature=feature, preferred_slug=preferred_provider)
        if not candidates:
            raise ProviderNotConfiguredError(
                "No live translation provider is configured or enabled.",
                details={
                    "available_adapters": [a.slug for a in provider_registry.all()],
                    "feature": feature,
                },
            )

        src = source_language or "auto"
        pair_eligible: list[tuple[TranslationProvider, BaseTranslationProvider]] = [
            (prov, adapter)
            for prov, adapter in candidates
            if self._supports_direction(db, prov.id, src, target_language, feature)
        ]

        if not pair_eligible:
            raise UnsupportedCapabilityError(
                f"The direction '{src}' -> '{target_language}' is not verified for feature '{feature}' "
                "by any currently enabled translation provider.",
                code="UNSUPPORTED_LANGUAGE_PAIR",
                details={"source_language": src, "target_language": target_language, "feature": feature},
            )
        cooling_down = self._cooling_down_details(pair_eligible)
        eligible = [
            pair
            for pair in pair_eligible
            if provider_health.is_available(pair[0].slug)
        ]
        if not eligible:
            retry_after = min(int(item["retry_after_seconds"]) for item in cooling_down)
            raise ProviderUnavailableError(
                f"All providers supporting '{src}' to '{target_language}' are temporarily cooling down. "
                f"Retry in {retry_after} seconds.",
                code="PROVIDERS_TEMPORARILY_UNAVAILABLE",
                details={
                    "source_language": src,
                    "target_language": target_language,
                    "retry_after_seconds": retry_after,
                    "cooling_down_providers": cooling_down,
                },
            )

        normalized_inputs = [
            normalize_source_text(t, unwrap_lines=True, fix_ocr_spacing=True) or t
            for t in texts
        ]

        last_error: Optional[Exception] = None
        all_unsupported = True
        provider_failures: list[tuple[str, Exception]] = []
        pair_cooldowns: list[dict[str, int | str]] = []
        for prov, adapter in eligible:
            provider_source = src
            try:
                provider_source = await self._source_for_provider(
                    db, "\n".join(normalized_inputs), src, adapter
                )
                if provider_source != src and not self._supports_direction(
                    db, prov.id, provider_source, target_language, feature
                ):
                    continue
                pair_retry_after = provider_health.pair_retry_after_seconds(
                    prov.slug,
                    provider_source,
                    target_language,
                    feature,
                )
                if pair_retry_after is not None:
                    pair_cooldowns.append(
                        {
                            "provider": prov.slug,
                            "reason": "no_recent_match",
                            "retry_after_seconds": pair_retry_after,
                        }
                    )
                    continue
                outputs = await adapter.translate_batch(
                    texts=normalized_inputs,
                    target_language=target_language,
                    source_language=provider_source,
                )
                if len(outputs) != len(normalized_inputs):
                    raise ProviderUnavailableError(
                        f"Provider '{prov.slug}' returned {len(outputs)} segments for {len(normalized_inputs)} inputs."
                    )
                for src_text, out in zip(normalized_inputs, outputs):
                    out.translated_text = clean_translated_text(
                        out.translated_text,
                        source_text=src_text,
                        target_language=target_language,
                    )
                    output_error = validate_translation_output(
                        out.translated_text, source_text=src_text
                    )
                    if output_error:
                        raise ProviderUnavailableError(
                            f"Provider '{prov.slug}' failed batch output validation: {output_error}",
                            details={"provider": prov.slug, "failure_kind": "invalid_response"},
                        )
                    out.detected_source_language = self._normalize_detected_source(
                        out.detected_source_language, provider_source
                    )
                effective_source = provider_source
                if not is_explicit_source(effective_source):
                    effective_source = next(
                        (
                            out.detected_source_language
                            for out in outputs
                            if is_explicit_source(out.detected_source_language)
                        ),
                        "",
                    )
                self._record_pair_capability(
                    db,
                    prov.id,
                    effective_source,
                    target_language,
                    feature,
                    True,
                    "Provider returned non-empty translations for this pair.",
                )
                provider_health.note_success(prov.slug)
                return outputs
            except Exception as exc:
                last_error = exc
                provider_failures.append((prov.slug, exc))
                provider_health.note_failure(prov.slug, exc)
                if (
                    getattr(exc, "code", None) == "PROVIDER_NO_REVIEWED_TRANSLATION"
                    and is_explicit_source(provider_source)
                ):
                    provider_health.note_pair_no_result(
                        prov.slug,
                        provider_source,
                        target_language,
                        feature,
                    )
                if isinstance(exc, UnsupportedCapabilityError) and self._should_cache_unsupported(exc):
                    self._record_pair_capability(
                        db,
                        prov.id,
                        provider_source,
                        target_language,
                        feature,
                        False,
                        "Provider rejected this language pair as unsupported.",
                    )
                if not isinstance(exc, UnsupportedCapabilityError):
                    all_unsupported = False
                logger.warning(
                    "Provider batch translation attempt failed",
                    extra={"provider": prov.slug, "error_code": getattr(exc, "code", type(exc).__name__)},
                )
                continue

        if last_error and all_unsupported and not cooling_down and not pair_cooldowns and isinstance(last_error, UnsupportedCapabilityError):
            raise last_error
        if cooling_down and all_unsupported:
            retry_after = min(int(item["retry_after_seconds"]) for item in cooling_down)
            _, failure_details = self._provider_failure_details(provider_failures)
            raise ProviderUnavailableError(
                f"Supporting providers for '{src}' to '{target_language}' are temporarily cooling down. "
                f"Retry in {retry_after} seconds.",
                code="PROVIDERS_TEMPORARILY_UNAVAILABLE",
                details={
                    "source_language": src,
                    "target_language": target_language,
                    "retry_after_seconds": retry_after,
                    "cooling_down_providers": cooling_down,
                    "provider_failures": failure_details,
                    "pair_cooldown_providers": pair_cooldowns,
                },
            )
        if last_error:
            failure_summary, failure_details = self._provider_failure_details(provider_failures)
            cooling_down = self._cooling_down_details(pair_eligible)
            raise ProviderUnavailableError(
                f"All eligible providers failed to translate this batch. Provider failures: {failure_summary}",
                details={
                    "attempted_providers": [p.slug for p, _ in eligible],
                    "provider_failures": failure_details,
                    "cooling_down_providers": cooling_down,
                    "pair_cooldown_providers": pair_cooldowns,
                },
            )
        if pair_cooldowns:
            retry_after = min(int(item["retry_after_seconds"]) for item in pair_cooldowns)
            raise ProviderUnavailableError(
                f"No recent translation-memory match is available for this pair. Retry in {retry_after} seconds "
                "or configure another provider.",
                code="PROVIDERS_TEMPORARILY_UNAVAILABLE",
                details={
                    "source_language": src,
                    "target_language": target_language,
                    "retry_after_seconds": retry_after,
                    "pair_cooldown_providers": pair_cooldowns,
                },
            )
        raise ProviderUnavailableError("Batch translation failed.")

    async def route_detect(self, db: Session, text: str) -> DetectionOutput:
        candidates = self._ordered_enabled_adapters(db, feature="detect")
        last_error: Optional[Exception] = None
        for prov, adapter in candidates:
            if getattr(adapter, "detection_uses_translation_endpoint", False):
                continue
            try:
                output = await adapter.detect(text)
                if not is_explicit_source(output.language_code) or not is_plausible_language_code(
                    output.language_code
                ):
                    raise ProviderUnavailableError(
                        f"Provider '{prov.slug}' returned an empty or invalid language detection result.",
                        details={"provider": prov.slug},
                    )
                return output
            except NotImplementedError:
                continue
            except Exception as exc:
                last_error = exc
                logger.warning(
                    "Provider language detection failed",
                    extra={"provider": prov.slug, "error_code": getattr(exc, "code", type(exc).__name__)},
                )

        local_output = detect_language_locally(text)
        if local_output:
            return local_output

        if not candidates:
            raise ProviderNotConfiguredError(
                "No language detection provider is configured, and the text could not be detected locally. "
                "Select the source language manually or configure a detection provider.",
                details={"feature": "detect"},
            )
        if last_error is None:
            raise ValidationAppError(
                "The source language could not be detected confidently. Please select it manually.",
                code="LANGUAGE_DETECTION_UNCERTAIN",
            )

        error_message = str(last_error).strip() or type(last_error).__name__
        raise ProviderUnavailableError(
            "Language detection failed across configured providers: "
            f"{error_message} Select the source language manually and retry."
        )


provider_router = ProviderRouter()
