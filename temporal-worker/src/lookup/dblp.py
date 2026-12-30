"""
DBLP client (#15): search computer-science publications by title.

DBLP has no lookup by DOI, so it is only searched by title (`/search/publ/api`, JSON, top 5).
It covers CS conferences and journals, including proceedings that Crossref and arXiv miss.

DBLP publishes no rate limit and protects its website with bot protection, so the client spaces
its requests by DBLP_MIN_INTERVAL seconds (1 s by default, our choice) within a worker process.

Quirks of the answer the client absorbs: one author is an object instead of a list; author names
can carry a disambiguation number ("Wei Wang 0001"); titles end with a period; the year is a
string; with no hits there is no "hit" key at all.

Same three outcomes as every client: records; [] (DBLP answered and has no such paper);
SourceError (DBLP could not answer). An answer that reports hits but holds none is
`bad_response` (an emptied answer, S3).
"""

from __future__ import annotations

import os
import re
from typing import Any

from .arxiv import normalise_arxiv_id
from .errors import SourceError
from .http import get_json
from .models import SourceRecord, normalise_doi
from .spacing import Spacing

BASE_URL_ENV = "DBLP_BASE_URL"  # tests point this at a local server
DEFAULT_BASE_URL = "https://dblp.org"
MIN_INTERVAL_ENV = "DBLP_MIN_INTERVAL"  # seconds between requests; tests set 0
DEFAULT_MIN_INTERVAL = 1.0
SEARCH_RESULTS = 5  # candidates per search, as agreed in #15
MAX_SEARCH_CHARS = 300
REQUEST_TIMEOUT_SECONDS = 20.0

HOMONYM_NUMBER = re.compile(r"\s+\d{4}$")  # "Wei Wang 0001"

_spacing = Spacing()


class DblpClient:
    def __init__(self, base_url: str | None = None, min_interval: float | None = None, timeout: float = REQUEST_TIMEOUT_SECONDS):
        self.base_url = (base_url or os.getenv(BASE_URL_ENV) or DEFAULT_BASE_URL).rstrip("/")
        self.min_interval = min_interval if min_interval is not None else float(os.getenv(MIN_INTERVAL_ENV, DEFAULT_MIN_INTERVAL))
        self.timeout = timeout

    async def search(self, title: str, results: int = SEARCH_RESULTS) -> list[SourceRecord]:
        """Up to `results` candidates for a title."""
        query = " ".join(re.sub(r"[^\w\s\-:']", " ", title).split())[:MAX_SEARCH_CHARS]
        if not query:
            raise SourceError("dblp", "bad_request", "empty title")
        await _spacing.wait(self.min_interval)
        body = await get_json(
            "dblp",
            f"{self.base_url}/search/publ/api",
            {"q": query, "format": "json", "h": results},
            {"User-Agent": "DIAOS citation verifier", "Accept": "application/json"},
            self.timeout,
        )
        hits = ((body or {}).get("result") or {}).get("hits") if isinstance(body, dict) else None
        if not isinstance(hits, dict):
            raise SourceError("dblp", "bad_response", "answer has no hits")
        found = hits.get("hit") or []
        if isinstance(found, dict):
            found = [found]
        total = _int(hits.get("@total"))
        if not found and total and total > 0:
            raise SourceError("dblp", "bad_response", f"search reports {total} hits but returned none")
        return [to_record(hit) for hit in found[:results] if isinstance(hit, dict) and isinstance(hit.get("info"), dict)]


def _int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def to_record(hit: dict[str, Any]) -> SourceRecord:
    """A DBLP hit in the common record format; the hit itself is kept as `raw`."""
    info = hit["info"]
    authors = (info.get("authors") or {}).get("author") or []
    if isinstance(authors, dict):
        authors = [authors]
    doi = normalise_doi(info.get("doi"))
    year = _int(info.get("year"))
    venue = info.get("venue")
    return SourceRecord(
        source="dblp",
        source_id=info.get("key") or hit.get("@id") or "",
        title=(info.get("title") or "").strip().rstrip(".") or None,
        authors=[name for name in (_surname(author) for author in authors) if name],
        year=year,
        doi=doi,
        arxiv_id=normalise_arxiv_id(doi) if doi and doi.startswith("10.48550/arxiv.") else None,
        venue=", ".join(venue) if isinstance(venue, list) else venue,
        url=info.get("url") or info.get("ee"),
        raw=hit,
    )


def _surname(author: Any) -> str | None:
    name = author.get("text") if isinstance(author, dict) else author
    if not isinstance(name, str) or not name.strip():
        return None
    return HOMONYM_NUMBER.sub("", name.strip()).split()[-1]
