"""
The one HTTP GET all source clients share (#15): it turns every way a request can fail into a
SourceError with a fixed type, so the clients only deal with answers.
"""

from __future__ import annotations

from typing import Any

import httpx

from .errors import SourceError, retry_after_from_header
from .models import Source


async def get_json(
    source: Source,
    url: str,
    params: dict[str, Any],
    headers: dict[str, str],
    timeout: float,
    not_found_is_empty: bool = False,
) -> Any:
    """
    The decoded JSON body of a 2xx answer; None for a 404 when `not_found_is_empty` (a lookup of
    an id the source does not know). Raises SourceError for everything else.
    """
    try:
        async with httpx.AsyncClient(timeout=timeout, headers=headers) as client:
            response = await client.get(url, params=params)
    except httpx.TimeoutException as error:
        raise SourceError(source, "timeout", f"timed out: {error}") from error
    except httpx.TransportError as error:
        raise SourceError(source, "unreachable", f"could not connect: {error}") from error

    status = response.status_code
    if status == 404 and not_found_is_empty:
        return None
    if status == 429:
        reason = response.text[:200]
        retry_after = retry_after_from_header(response.headers.get("Retry-After") or response.headers.get("X-RateLimit-Reset"))
        raise SourceError(source, "rate_limited", f"rate limited (429): {reason}", retry_after)
    if status >= 500:
        raise SourceError(source, "server_error", f"server error ({status})")
    if status >= 400:
        raise SourceError(source, "bad_request", f"request refused ({status}): {response.text[:200]}")
    try:
        return response.json()
    except ValueError as error:
        raise SourceError(source, "bad_response", f"answer is not valid JSON ({len(response.content)} bytes)") from error
