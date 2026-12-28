from __future__ import annotations

import asyncio

import httpx

from app.core.exceptions import ProviderUnavailableError

# Tests set this to 0 so backoff does not slow the suite.
BACKOFF_BASE_SECONDS = 0.4
_TRANSIENT_STATUS = {500, 502, 503, 504}


async def send_with_backoff(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    provider: str,
    attempts: int = 2,
    **kwargs,
) -> httpx.Response:
    """Send one provider request. Rate limits are not retried; timeouts and 5xx are retried with backoff."""
    delay = BACKOFF_BASE_SECONDS
    last_timeout: Exception | None = None
    last_transport: Exception | None = None
    response: httpx.Response | None = None

    for attempt in range(max(1, attempts)):
        try:
            response = await client.request(method, url, **kwargs)
        except httpx.TimeoutException as exc:
            last_timeout = exc
            if attempt + 1 >= attempts:
                raise ProviderUnavailableError(
                    f"{provider} timed out. Wait a moment and try again.",
                    details={"provider": provider, "failure_kind": "timeout"},
                ) from exc
            await asyncio.sleep(delay)
            delay *= 2
            continue
        except httpx.TransportError as exc:
            last_transport = exc
            if attempt + 1 >= attempts:
                raise ProviderUnavailableError(
                    f"{provider} could not be reached. Wait a moment and try again.",
                    details={"provider": provider, "failure_kind": "outage", "cause": str(exc)},
                ) from exc
            await asyncio.sleep(delay)
            delay *= 2
            continue

        if response.status_code == 429:
            raise ProviderUnavailableError(
                f"{provider} is temporarily rate-limited. Wait a moment and try again.",
                code="PROVIDER_RATE_LIMITED",
                details={"provider": provider, "status_code": 429, "failure_kind": "rate_limit"},
            )
        if response.status_code in _TRANSIENT_STATUS and attempt + 1 < attempts:
            await asyncio.sleep(delay)
            delay *= 2
            continue
        if response.status_code in _TRANSIENT_STATUS:
            raise ProviderUnavailableError(
                f"{provider} is temporarily unavailable (HTTP {response.status_code}).",
                details={
                    "provider": provider,
                    "status_code": response.status_code,
                    "failure_kind": "outage",
                },
            )
        return response

    if last_timeout:
        raise ProviderUnavailableError(
            f"{provider} timed out. Wait a moment and try again.",
            details={"provider": provider, "failure_kind": "timeout"},
        )
    raise ProviderUnavailableError(
        f"{provider} could not be reached.",
        details={"provider": provider, "failure_kind": "outage", "cause": str(last_transport) if last_transport else None},
    )
