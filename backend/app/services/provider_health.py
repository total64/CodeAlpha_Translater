from __future__ import annotations

import time
from typing import Optional

import httpx

from app.core.exceptions import ProviderUnavailableError, UnsupportedCapabilityError, ValidationAppError

_OPEN_BASE_SECONDS = {"rate_limit": 30.0, "timeout": 8.0, "outage": 12.0}
_OPEN_CAP_SECONDS = {"rate_limit": 300.0, "timeout": 60.0, "outage": 120.0}
_TRACKED_KINDS = set(_OPEN_BASE_SECONDS)
_PAIR_NO_RESULT_COOLDOWN_SECONDS = 300.0


def failure_kind(exc: BaseException) -> str:
    """Classify a provider exception so the router can back off without hiding the cause."""
    details = getattr(exc, "details", None) or {}
    declared = details.get("failure_kind")
    if isinstance(declared, str) and declared:
        return declared
    if isinstance(exc, UnsupportedCapabilityError):
        return "unsupported"
    if isinstance(exc, ValidationAppError):
        return "validation"
    if isinstance(exc, (httpx.TimeoutException, TimeoutError)):
        return "timeout"
    if isinstance(exc, httpx.TransportError):
        return "outage"
    code = getattr(exc, "code", "") or ""
    if code == "PROVIDER_RATE_LIMITED":
        return "rate_limit"
    status = details.get("status_code")
    if status == 429:
        return "rate_limit"
    if status in {500, 502, 503, 504}:
        return "outage"
    message = str(exc).lower()
    if "rate-limit" in message or "rate limited" in message or "too many requests" in message:
        return "rate_limit"
    if "timed out" in message or "timeout" in message:
        return "timeout"
    if isinstance(exc, ProviderUnavailableError):
        return "provider_error"
    return "provider_error"


class ProviderHealthTracker:
    """In-process circuit breaker. Rate-limited providers are skipped until cooldown ends."""

    def __init__(self) -> None:
        self._states: dict[str, dict] = {}
        self._pair_no_result_until: dict[tuple[str, str, str, str], float] = {}

    def reset(self) -> None:
        self._states.clear()
        self._pair_no_result_until.clear()

    def is_available(self, slug: str) -> bool:
        state = self._states.get(slug)
        if not state:
            return True
        return time.monotonic() >= state["open_until"]

    def retry_after_seconds(self, slug: str) -> Optional[int]:
        state = self._states.get(slug)
        if not state:
            return None
        remaining = state["open_until"] - time.monotonic()
        if remaining <= 0:
            return None
        return max(1, int(remaining + 0.999))

    def soonest_retry_seconds(self, slugs: list[str]) -> Optional[int]:
        waits = [self.retry_after_seconds(slug) for slug in slugs]
        present = [wait for wait in waits if wait is not None]
        return min(present) if present else None

    def note_pair_no_result(
        self,
        slug: str,
        source_code: str,
        target_code: str,
        feature: str,
    ) -> None:
        key = (slug, source_code.lower(), target_code.lower(), feature)
        self._pair_no_result_until[key] = time.monotonic() + _PAIR_NO_RESULT_COOLDOWN_SECONDS

    def pair_retry_after_seconds(
        self,
        slug: str,
        source_code: str,
        target_code: str,
        feature: str,
    ) -> Optional[int]:
        key = (slug, source_code.lower(), target_code.lower(), feature)
        open_until = self._pair_no_result_until.get(key)
        if open_until is None:
            return None
        remaining = open_until - time.monotonic()
        if remaining <= 0:
            self._pair_no_result_until.pop(key, None)
            return None
        return max(1, int(remaining + 0.999))

    def note_success(self, slug: str) -> None:
        self._states.pop(slug, None)

    def note_failure(self, slug: str, exc: BaseException) -> str:
        kind = failure_kind(exc)
        if kind not in _TRACKED_KINDS:
            return kind
        state = self._states.get(slug) or {"failures": 0}
        state["failures"] = int(state["failures"]) + 1
        delay = min(
            _OPEN_CAP_SECONDS[kind],
            _OPEN_BASE_SECONDS[kind] * (2 ** (state["failures"] - 1)),
        )
        state["open_until"] = time.monotonic() + delay
        state["kind"] = kind
        self._states[slug] = state
        return kind


provider_health = ProviderHealthTracker()
