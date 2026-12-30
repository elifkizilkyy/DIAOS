"""
The paper finder (#15): which sources to ask about one reference, how, and when to stop.

Plain logic with no Temporal import, so it runs inside a workflow and in unit tests alike. It
only names activities; `run` executes one and returns its SourceOutcome. In the workflow, `run`
also turns an activity that still fails after all retries into a `failed` outcome
(src/workflows/reference_lookup.py).

The order, as agreed in #15:
1. Identifiers first: a DOI or arXiv ID is looked up in every source that can (free, exact).
2. Early stop: when a source answers with a record carrying the same DOI or arXiv ID, the
   searches are not needed. They are recorded as `skipped` with that reason, not left out.
3. Otherwise every enabled source is searched (title or printed reference), in parallel, so
   `not_found` can rest on every applicable source having answered with nothing.

Disabled sources (DBLP by default, F-010) are recorded as `skipped` too, so a report always shows
every source and why it was or was not asked.
"""

from __future__ import annotations

import asyncio
import re
from typing import Awaitable, Callable

from .models import LookupResult, ReferenceQuery, Source, SourceOutcome, SourceRecord, normalise_doi

Run = Callable[[str, ReferenceQuery], Awaitable[SourceOutcome]]

# activity name -> source
ID_LOOKUPS: dict[str, Source] = {
    "crossref_lookup_doi": "crossref",
    "openalex_lookup_id": "openalex",
    "arxiv_lookup_id": "arxiv",
}
SEARCHES: dict[str, Source] = {
    "crossref_search": "crossref",
    "openalex_search": "openalex",
    "arxiv_search": "arxiv",
    "dblp_search": "dblp",
}
ALL_SOURCES: tuple[Source, ...] = ("crossref", "openalex", "arxiv", "dblp")
DEFAULT_ENABLED: frozenset[Source] = frozenset({"crossref", "openalex", "arxiv"})  # DBLP: F-010
DISABLED_REASON = {"dblp": "disabled: DBLP turns automated clients away (bot protection, F-010)"}

ARXIV_DOI_PREFIX = "10.48550/arxiv."


def _plain_arxiv_id(value: str | None) -> str | None:
    """'arXiv:1706.03762v5' -> '1706.03762' (no httpx import here: this module runs in workflows)."""
    if not value:
        return None
    text = value.strip().lower().removeprefix("arxiv:")
    return re.sub(r"v\d+$", "", text) or None


def _arxiv_id(query: ReferenceQuery) -> str | None:
    if query.arxiv_id:
        return _plain_arxiv_id(query.arxiv_id)
    doi = normalise_doi(query.doi)
    return _plain_arxiv_id(doi[len(ARXIV_DOI_PREFIX):]) if doi and doi.startswith(ARXIV_DOI_PREFIX) else None


def id_lookups(query: ReferenceQuery, enabled: frozenset[Source]) -> list[str]:
    """The identifier lookups worth running for this reference."""
    doi, arxiv_id = normalise_doi(query.doi), _arxiv_id(query)
    steps = []
    if doi and not doi.startswith(ARXIV_DOI_PREFIX):
        steps.append("crossref_lookup_doi")
    if doi or arxiv_id or query.pmid:
        steps.append("openalex_lookup_id")
    if arxiv_id:
        steps.append("arxiv_lookup_id")
    return [step for step in steps if ID_LOOKUPS[step] in enabled]


def searches(query: ReferenceQuery, enabled: frozenset[Source]) -> list[str]:
    """The searches worth running: by title, or (Crossref, OpenAlex) by the printed reference."""
    has_title = bool((query.title or "").strip())
    has_text = bool(query.raw_text.strip())
    steps = []
    if has_text or has_title:
        steps += ["crossref_search", "openalex_search"]
    if has_title:
        steps += ["arxiv_search", "dblp_search"]
    return [step for step in steps if SEARCHES[step] in enabled]


def same_identifier(record: SourceRecord, query: ReferenceQuery) -> bool:
    """Whether a record carries the reference's own DOI or arXiv ID (exact, after normalising)."""
    doi, arxiv_id = normalise_doi(query.doi), _arxiv_id(query)
    if doi and record.doi and record.doi == doi:
        return True
    return bool(arxiv_id and _plain_arxiv_id(record.arxiv_id) == arxiv_id)


def _identifier_hit(outcomes: list[SourceOutcome], query: ReferenceQuery) -> SourceOutcome | None:
    for outcome in outcomes:
        if outcome.status == "answered" and any(same_identifier(record, query) for record in outcome.records):
            return outcome
    return None


async def find_paper(query: ReferenceQuery, run: Run, enabled: frozenset[Source] = DEFAULT_ENABLED) -> LookupResult:
    """Ask the sources about one reference; every source appears in the result, asked or not."""
    outcomes: list[SourceOutcome] = []

    first = id_lookups(query, enabled)
    if first:
        outcomes += await asyncio.gather(*(run(step, query) for step in first))

    hit = _identifier_hit(outcomes, query)
    later = searches(query, enabled)
    if hit:
        reason = f"not needed: {hit.source} returned the reference's own identifier ({hit.query})"
        outcomes += [SourceOutcome(source=SEARCHES[step], query=step, status="skipped", error=reason) for step in later]
    elif later:
        outcomes += await asyncio.gather(*(run(step, query) for step in later))

    asked = {outcome.source for outcome in outcomes}
    for source in ALL_SOURCES:
        if source not in enabled:
            outcomes.append(SourceOutcome(source=source, query="", status="skipped", error=DISABLED_REASON.get(source, "disabled")))
        elif source not in asked:
            outcomes.append(SourceOutcome(source=source, query="", status="skipped", error="nothing to ask: no identifier or title it can use"))
    return LookupResult(reference_id=query.reference_id, outcomes=outcomes)
