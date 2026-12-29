"""
arXiv client (#15): look up a reference by arXiv ID, or search by title.

arXiv answers in Atom XML, and it reports some errors inside a normal answer: a malformed ID
gives a feed with one entry whose author is "arXiv api core" and whose summary names the error.
Such an entry is an error, never a found paper.

Rate limit: one request every 3 seconds, one connection at a time, for all our machines together
(arXiv API terms of use). The client spaces its own requests by ARXIV_MIN_INTERVAL seconds within
one worker process; spacing across workers is part of #31.

Same three outcomes as every client: records; [] (arXiv answered and has no such paper);
SourceError (arXiv could not answer). A feed that reports results but holds no entries, or is not
valid XML (cut off), is `bad_response`.

One limit to know: an answer emptied on the way (all entries and the result count removed, S3)
is indistinguishable from a real "no such paper"; only asking other sources (#16) catches it.
"""

from __future__ import annotations

import asyncio
import os
import re
import threading
import time
import xml.etree.ElementTree as ET
from typing import Any

from .errors import SourceError
from .http import get_text
from .models import SourceRecord, normalise_doi

BASE_URL_ENV = "ARXIV_BASE_URL"  # tests point this at a local server
DEFAULT_BASE_URL = "https://export.arxiv.org/api"
MIN_INTERVAL_ENV = "ARXIV_MIN_INTERVAL"  # seconds between requests; tests set 0
DEFAULT_MIN_INTERVAL = 3.0
SEARCH_RESULTS = 5  # candidates per search, as agreed in #15
REQUEST_TIMEOUT_SECONDS = 20.0

ATOM = "{http://www.w3.org/2005/Atom}"
ARXIV = "{http://arxiv.org/schemas/atom}"
OPENSEARCH = "{http://a9.com/-/spec/opensearch/1.1/}"
API_AUTHOR = "arXiv api core"

# So the entry kept as evidence reads like arXiv's own XML (<entry>, <arxiv:doi>), not <ns0:entry>.
ET.register_namespace("", ATOM.strip("{}"))
ET.register_namespace("arxiv", ARXIV.strip("{}"))
ET.register_namespace("opensearch", OPENSEARCH.strip("{}"))

# Words left out of the fallback search: too common to narrow it, and arXiv may drop them anyway.
STOP_WORDS = {"about", "after", "also", "among", "based", "between", "beyond", "from", "into", "more", "only", "over",
              "than", "that", "their", "them", "then", "there", "these", "they", "this", "through", "towards", "under",
              "using", "very", "what", "when", "where", "which", "while", "with", "within", "without", "your"}
MAX_KEYWORDS = 8

NEW_STYLE_ID = re.compile(r"^\d{4}\.\d{4,5}$")
OLD_STYLE_ID = re.compile(r"^[a-z\-]+(\.[A-Z]{2})?/\d{7}$")
ARXIV_DOI_PREFIX = "10.48550/arxiv."


def normalise_arxiv_id(value: str | None) -> str | None:
    """'arXiv:1706.03762v7', 'https://arxiv.org/abs/1706.03762' or arXiv's DOI → '1706.03762'."""
    if not value:
        return None
    text = value.strip()
    if text.lower().startswith(ARXIV_DOI_PREFIX):
        text = text[len(ARXIV_DOI_PREFIX):]
    text = re.sub(r"^(https?://)?(www\.)?(export\.)?arxiv\.org/(abs|pdf)/", "", text, flags=re.IGNORECASE)
    text = re.sub(r"^arxiv:", "", text, flags=re.IGNORECASE)
    text = re.sub(r"(v\d+)?(\.pdf)?$", "", text)
    return text or None


def is_arxiv_id(value: str) -> bool:
    return bool(NEW_STYLE_ID.match(value) or OLD_STYLE_ID.match(value))


class _Spacing:
    """Keeps requests at least `interval` seconds apart within this process, across event loops."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._next_free = 0.0

    async def wait(self, interval: float) -> None:
        if interval <= 0:
            return
        with self._lock:
            now = time.monotonic()
            start = max(now, self._next_free)
            self._next_free = start + interval
        if start > now:
            await asyncio.sleep(start - now)


_spacing = _Spacing()


class ArxivClient:
    def __init__(self, base_url: str | None = None, min_interval: float | None = None, timeout: float = REQUEST_TIMEOUT_SECONDS):
        self.base_url = (base_url or os.getenv(BASE_URL_ENV) or DEFAULT_BASE_URL).rstrip("/")
        self.min_interval = min_interval if min_interval is not None else float(os.getenv(MIN_INTERVAL_ENV, DEFAULT_MIN_INTERVAL))
        self.timeout = timeout

    async def lookup(self, arxiv_id: str) -> list[SourceRecord]:
        """The paper with this arXiv ID, or [] if arXiv has none."""
        normalised = normalise_arxiv_id(arxiv_id)
        if not normalised or not is_arxiv_id(normalised):
            raise SourceError("arxiv", "bad_request", f"not an arXiv ID: {arxiv_id!r}")
        records = await self._query({"id_list": normalised, "max_results": 1})
        # An id_list query only ever answers for that id; anything else is not the paper asked for.
        return [record for record in records if record.arxiv_id == normalised]

    async def search(self, title: str, results: int = SEARCH_RESULTS) -> list[SourceRecord]:
        """
        Up to `results` candidates for a title. First the title as a phrase (ti:"..."); if that
        finds nothing, once more with its meaningful words only, so a reference that words the
        title slightly differently (a word changed, missing or added) still finds the paper.

        arXiv matches whole words and has no fuzzy search: a misspelled word finds nothing here.
        Crossref and OpenAlex search fuzzily, so a typo is caught there (#16 asks them all).

        Never every word with AND: arXiv drops stop words such as "is", "all", "you", and a query
        that requires them finds nothing (checked live: 0 results for "Attention Is All You Need").
        """
        words = re.sub(r"[^\w\s\-]", " ", title).split()
        if not words:
            raise SourceError("arxiv", "bad_request", "empty title")
        records = await self._query({"search_query": 'ti:"' + " ".join(words) + '"', "max_results": results})
        if records:
            return records
        keywords = [word for word in words if len(word) >= 4 and word.lower() not in STOP_WORDS][:MAX_KEYWORDS]
        if not keywords:
            return records
        return await self._query({"search_query": " AND ".join(f"ti:{word}" for word in keywords), "max_results": results})

    async def _query(self, params: dict[str, Any]) -> list[SourceRecord]:
        await _spacing.wait(self.min_interval)
        text = await get_text("arxiv", f"{self.base_url}/query", params, {"User-Agent": "DIAOS citation verifier"}, self.timeout)
        try:
            feed = ET.fromstring(text)
        except ET.ParseError as error:
            raise SourceError("arxiv", "bad_response", f"answer is not valid XML ({len(text)} characters)") from error
        if feed.tag != f"{ATOM}feed":
            raise SourceError("arxiv", "bad_response", "answer is not an Atom feed")

        entries = feed.findall(f"{ATOM}entry")
        for entry in entries:
            if _is_api_error(entry):
                message = (entry.findtext(f"{ATOM}summary") or "error").strip()
                kind = "bad_request" if "incorrect" in message.lower() or "malformed" in message.lower() else "bad_response"
                raise SourceError("arxiv", kind, f"arXiv reported an error: {message}")

        total = _int(feed.findtext(f"{OPENSEARCH}totalResults"))
        papers = [entry for entry in entries if (entry.findtext(f"{ATOM}title") or "").strip()]
        if not papers and total and total > 0 and not params.get("id_list"):
            raise SourceError("arxiv", "bad_response", f"search reports {total} results but returned none")
        return [to_record(entry) for entry in papers]


def _is_api_error(entry: ET.Element) -> bool:
    authors = [(author.findtext(f"{ATOM}name") or "").strip() for author in entry.findall(f"{ATOM}author")]
    return API_AUTHOR in authors or "/api/errors" in (entry.findtext(f"{ATOM}id") or "")


def _int(text: str | None) -> int | None:
    try:
        return int(text) if text is not None else None
    except ValueError:
        return None


def to_record(entry: ET.Element) -> SourceRecord:
    """An Atom entry in the common record format; the entry's XML is kept as `raw`."""
    abs_url = (entry.findtext(f"{ATOM}id") or "").strip()
    arxiv_id = normalise_arxiv_id(abs_url)
    published = (entry.findtext(f"{ATOM}published") or "").strip()
    return SourceRecord(
        source="arxiv",
        source_id=arxiv_id or abs_url,
        title=" ".join((entry.findtext(f"{ATOM}title") or "").split()) or None,
        authors=[name.split()[-1] for name in (" ".join((author.findtext(f"{ATOM}name") or "").split()) for author in entry.findall(f"{ATOM}author")) if name],
        year=int(published[:4]) if published[:4].isdigit() else None,  # the year of version 1
        doi=normalise_doi(entry.findtext(f"{ARXIV}doi")),
        arxiv_id=arxiv_id,
        venue=" ".join((entry.findtext(f"{ARXIV}journal_ref") or "").split()) or None,
        url=f"https://arxiv.org/abs/{arxiv_id}" if arxiv_id else abs_url or None,
        raw={"atom": ET.tostring(entry, encoding="unicode")},
    )
