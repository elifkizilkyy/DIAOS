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
    response = await _get(source, url, params, headers, timeout, not_found_is_empty)
    if response is None:
        return None
    try:
        return response.json()
    except ValueError as error:
        raise SourceError(source, "bad_response", f"answer is not valid JSON ({len(response.content)} bytes)") from error


async def get_text(source: Source, url: str, params: dict[str, Any], headers: dict[str, str], timeout: float) -> str:
    """The body of a 2xx answer as text (for XML sources such as arXiv). Raises SourceError otherwise."""
    response = await _get(source, url, params, headers, timeout, not_found_is_empty=False)
    return response.text


async def _get(
    source: Source,
    url: str,
    params: dict[str, Any],
    headers: dict[str, str],
    timeout: float,
    not_found_is_empty: bool,
) -> httpx.Response | None:
    """A 2xx response, or None for a 404 when `not_found_is_empty`; SourceError for the rest."""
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
    if _is_bot_challenge(response):
        raise SourceError(source, "blocked", f"turned away by bot protection (HTTP {status}, {len(response.content)} bytes of HTML)")
    return response


# Markers of a bot-protection page answered in place of the data (e.g. Anubis, which DBLP uses:
# HTTP 202 and an HTML page "Making sure you're not a bot!"). The client never tries to pass it.
BOT_CHALLENGE_MARKERS = ("making sure you&#39;re not a bot", "making sure you're not a bot", "/.within.website/", "anubis")


def _is_bot_challenge(response: httpx.Response) -> bool:
    if "html" not in response.headers.get("content-type", "").lower():
        return False
    head = response.text[:4000].lower()
    return any(marker in head for marker in BOT_CHALLENGE_MARKERS)
