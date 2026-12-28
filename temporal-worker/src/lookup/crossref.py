"""
Crossref client (#15): look up a reference by DOI, or search with the reference as printed.

Crossref covers journals and proceedings with Crossref DOIs; arXiv's DataCite DOIs (10.48550/...)
are not in it. The polite pool needs a contact address (CONTACT_EMAIL): 10 requests/s for single
DOIs and 3/s for searches, 3 at a time; without it 5/s and 1/s, one at a time.

Every outcome is one of three, never mixed up:
- records: the source answered and knows these candidates;
- []: the source answered and knows no such paper (a DOI lookup's 404, a search with 0 results);
- SourceError: the source could not answer (timeouts, 429, 5xx, a broken or inconsistent body).

A search that reports results but delivers no items is inconsistent (an answer emptied on the
way, S3), so it raises `bad_response` instead of passing as "none found".
"""

from __future__ import annotations

import logging
import os
from typing import Any

import httpx

from .errors import SourceError, retry_after_from_header
from .models import SourceRecord, normalise_doi

logger = logging.getLogger(__name__)

BASE_URL_ENV = "CROSSREF_BASE_URL"  # tests point this at a local server
DEFAULT_BASE_URL = "https://api.crossref.org"
CONTACT_EMAIL_ENV = "CONTACT_EMAIL"
SEARCH_ROWS = 5  # candidates per search, as agreed in #15
REQUEST_TIMEOUT_SECONDS = 15.0


class CrossrefClient:
    def __init__(self, base_url: str | None = None, contact_email: str | None = None, timeout: float = REQUEST_TIMEOUT_SECONDS):
        self.base_url = (base_url or os.getenv(BASE_URL_ENV) or DEFAULT_BASE_URL).rstrip("/")
        self.contact_email = contact_email if contact_email is not None else os.getenv(CONTACT_EMAIL_ENV)
        self.timeout = timeout
        if not self.contact_email:
            logger.warning("CONTACT_EMAIL is not set: Crossref requests use the slower public pool")

    async def lookup_doi(self, doi: str) -> list[SourceRecord]:
        """The record for this DOI, or [] if Crossref knows no such DOI."""
        normalised = normalise_doi(doi)
        if not normalised:
            raise SourceError("crossref", "bad_request", "empty DOI")
        message = await self._get(f"/works/{normalised}", {}, not_found_is_empty=True)
        if message is None:
            return []
        if not isinstance(message, dict) or not message.get("DOI"):
            raise SourceError("crossref", "bad_response", f"DOI lookup for {normalised} returned no work record")
        return [to_record(message)]

    async def search(self, bibliographic: str, rows: int = SEARCH_ROWS) -> list[SourceRecord]:
        """Up to `rows` candidates for a reference as printed (Crossref's query.bibliographic)."""
        text = " ".join(bibliographic.split())
        if not text:
            raise SourceError("crossref", "bad_request", "empty search text")
        message = await self._get("/works", {"query.bibliographic": text, "rows": rows})
        if not isinstance(message, dict) or not isinstance(message.get("items"), list):
            raise SourceError("crossref", "bad_response", "search returned no item list")
        items = message["items"]
        total = message.get("total-results")
        if not items and isinstance(total, int) and total > 0:
            raise SourceError("crossref", "bad_response", f"search reports {total} results but returned none")
        return [to_record(item) for item in items[:rows] if isinstance(item, dict) and item.get("DOI")]

    async def _get(self, path: str, params: dict[str, Any], not_found_is_empty: bool = False) -> Any:
        """The `message` of a Crossref answer; None for a 404 when `not_found_is_empty`."""
        if self.contact_email:
            params = {**params, "mailto": self.contact_email}
        headers = {"User-Agent": "DIAOS citation verifier" + (f" (mailto:{self.contact_email})" if self.contact_email else "")}
        try:
            async with httpx.AsyncClient(timeout=self.timeout, headers=headers) as client:
                response = await client.get(self.base_url + path, params=params)
        except httpx.TimeoutException as error:
            raise SourceError("crossref", "timeout", f"timed out: {error}") from error
        except httpx.TransportError as error:
            raise SourceError("crossref", "unreachable", f"could not connect: {error}") from error

        status = response.status_code
        if status == 404 and not_found_is_empty:
            return None
        if status == 429:
            raise SourceError("crossref", "rate_limited", "rate limited (429)", retry_after_from_header(response.headers.get("Retry-After")))
        if status >= 500:
            raise SourceError("crossref", "server_error", f"server error ({status})")
        if status >= 400:
            raise SourceError("crossref", "bad_request", f"request refused ({status}): {response.text[:200]}")
        try:
            body = response.json()
        except ValueError as error:
            raise SourceError("crossref", "bad_response", f"answer is not valid JSON ({len(response.content)} bytes)") from error
        if not isinstance(body, dict) or body.get("status") != "ok" or "message" not in body:
            raise SourceError("crossref", "bad_response", "answer has no 'ok' message")
        return body["message"]


def to_record(work: dict[str, Any]) -> SourceRecord:
    """A Crossref work in the common record format; the work itself is kept as `raw`."""
    doi = normalise_doi(work.get("DOI"))
    titles = work.get("title") or []
    venues = work.get("container-title") or []
    return SourceRecord(
        source="crossref",
        source_id=doi or "",
        title=titles[0] if titles else None,
        authors=[name for name in (_surname(author) for author in work.get("author") or []) if name],
        year=_year(work),
        doi=doi,
        arxiv_id=None,
        venue=venues[0] if venues else (work.get("event") or {}).get("name"),
        url=f"https://doi.org/{doi}" if doi else work.get("URL"),
        raw=work,
    )


def _surname(author: dict[str, Any]) -> str | None:
    return author.get("family") or author.get("name")


def _year(work: dict[str, Any]) -> int | None:
    """The year of the first of these dates that Crossref gives."""
    for key in ("issued", "published-print", "published-online", "published", "created"):
        parts = (work.get(key) or {}).get("date-parts") or []
        if parts and parts[0] and isinstance(parts[0][0], int):
            return parts[0][0]
    return None
