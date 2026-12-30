"""
OpenAlex client (#15): look up a reference by DOI, arXiv ID or PMID, or search by title.

OpenAlex is the broadest source: it merges Crossref, PubMed, arXiv and more. An arXiv ID finds
the work that holds arXiv's DOI (10.48550/arXiv.<id>), so arXiv preprints are covered too.

Costs and limits (2026): single lookups are free; a search costs $0.001 of a daily budget of $1
with a free API key ($0.10 without), so about 1,000 searches a day; 30 requests/s with a key.
A 429 that names "daily_budget" means the budget is spent until X-RateLimit-Reset.

The key (OPENALEX_API_KEY) is sent as a Bearer header, not in the URL, so it never shows up in
logged request URLs; the recording layer filters the header too (#13).

Same three outcomes as every client: records; [] (the source answered and knows no such paper:
a 404 on lookup, a search with 0 results); SourceError (the source could not answer). A search
that reports results but delivers none is `bad_response` (an emptied answer, S3).
"""

from __future__ import annotations

import logging
import os
import re
from typing import Any

from .errors import SourceError
from .http import get_json
from .models import SourceRecord, normalise_doi

logger = logging.getLogger(__name__)

BASE_URL_ENV = "OPENALEX_BASE_URL"  # tests point this at a local server
DEFAULT_BASE_URL = "https://api.openalex.org"
API_KEY_ENV = "OPENALEX_API_KEY"
SEARCH_RESULTS = 5  # candidates per search, as agreed in #15
MAX_SEARCH_CHARS = 300  # OpenAlex refuses very long search queries (400 "Search query too long")
REQUEST_TIMEOUT_SECONDS = 15.0

# Only the fields a candidate needs; keeps answers and recordings small. The selected record is
# what is kept as `raw` evidence.
SELECT_FIELDS = "id,doi,title,display_name,publication_year,type,authorships,primary_location,locations,ids"

ARXIV_DOI_PREFIX = "10.48550/arxiv."
ARXIV_URL = re.compile(r"arxiv\.org/(?:abs|pdf)/([^?#]+?)(?:v\d+)?(?:\.pdf)?$", re.IGNORECASE)


class OpenAlexClient:
    def __init__(self, base_url: str | None = None, api_key: str | None = None, timeout: float = REQUEST_TIMEOUT_SECONDS):
        self.base_url = (base_url or os.getenv(BASE_URL_ENV) or DEFAULT_BASE_URL).rstrip("/")
        self.api_key = api_key if api_key is not None else os.getenv(API_KEY_ENV)
        self.timeout = timeout
        if not self.api_key:
            logger.warning("OPENALEX_API_KEY is not set: OpenAlex allows only a tenth of the daily budget")

    async def lookup(self, id_kind: str, value: str) -> list[SourceRecord]:
        """The work with this DOI, arXiv ID or PMID (`id_kind` "doi", "arxiv" or "pmid"), or []."""
        if id_kind not in ("doi", "arxiv", "pmid"):
            raise SourceError("openalex", "bad_request", f"unknown id kind {id_kind!r}")
        value = normalise_doi(value) if id_kind == "doi" else (value or "").strip()
        if not value:
            raise SourceError("openalex", "bad_request", f"empty {id_kind}")
        work = await get_json("openalex", f"{self.base_url}/works/{id_kind}:{value}", {"select": SELECT_FIELDS}, self._headers(), self.timeout, not_found_is_empty=True)
        if work is None:
            return []
        if not isinstance(work, dict) or not work.get("id"):
            raise SourceError("openalex", "bad_response", f"lookup of {id_kind}:{value} returned no work")
        return [to_record(work)]

    async def search(self, text: str, results: int = SEARCH_RESULTS) -> list[SourceRecord]:
        """Up to `results` candidates for a title (or, without one, the reference as printed)."""
        query = " ".join(text.split())[:MAX_SEARCH_CHARS]
        if not query:
            raise SourceError("openalex", "bad_request", "empty search text")
        body = await get_json("openalex", f"{self.base_url}/works", {"search": query, "per_page": results, "select": SELECT_FIELDS}, self._headers(), self.timeout)
        if not isinstance(body, dict) or not isinstance(body.get("results"), list):
            raise SourceError("openalex", "bad_response", "search returned no result list")
        works = body["results"]
        count = (body.get("meta") or {}).get("count")
        if not works and isinstance(count, int) and count > 0:
            raise SourceError("openalex", "bad_response", f"search reports {count} results but returned none")
        return [to_record(work) for work in works[:results] if isinstance(work, dict) and work.get("id")]

    def _headers(self) -> dict[str, str]:
        headers = {"User-Agent": "DIAOS citation verifier"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers


def to_record(work: dict[str, Any]) -> SourceRecord:
    """An OpenAlex work in the common record format; the (selected) work is kept as `raw`."""
    doi = normalise_doi(work.get("doi"))
    openalex_id = (work.get("id") or "").rsplit("/", 1)[-1]
    source = ((work.get("primary_location") or {}).get("source") or {})
    return SourceRecord(
        source="openalex",
        source_id=openalex_id,
        title=work.get("title") or work.get("display_name"),
        authors=[name for name in (_surname(authorship) for authorship in work.get("authorships") or []) if name],
        year=work.get("publication_year") if isinstance(work.get("publication_year"), int) else None,
        doi=doi,
        arxiv_id=_arxiv_id(doi, work),
        venue=source.get("display_name"),
        url=f"https://doi.org/{doi}" if doi else work.get("id"),
        raw=work,
    )


def _surname(authorship: dict[str, Any]) -> str | None:
    """The last word of the author's name: OpenAlex gives full names, matching needs surnames."""
    name = ((authorship.get("author") or {}).get("display_name") or authorship.get("raw_author_name") or "").strip()
    return name.split()[-1] if name else None


def _arxiv_id(doi: str | None, work: dict[str, Any]) -> str | None:
    """From arXiv's own DOI, else from an arxiv.org location; without a version suffix."""
    if doi and doi.startswith(ARXIV_DOI_PREFIX):
        return re.sub(r"v\d+$", "", doi[len(ARXIV_DOI_PREFIX):])
    for location in work.get("locations") or []:
        for key in ("landing_page_url", "pdf_url"):
            match = ARXIV_URL.search((location or {}).get(key) or "")
            if match:
                return match.group(1)
    return None
