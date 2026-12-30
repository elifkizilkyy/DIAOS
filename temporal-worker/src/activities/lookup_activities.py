"""
Lookup activities: one question to one source about one reference (#15).

Each activity raises when the source cannot answer, so Temporal retries it (REQ-R-05, CLAUDE.md):
- retryable errors (timeout, rate_limited, server_error, unreachable, bad_response) are retried
  under the source's retry policy; a 429's Retry-After sets the next delay;
- bad_request and blocked are non-retryable: the same request fails the same way, and a
  bot-protection page cannot be retried past.

The workflow turns a failure that survives all retries into a `failed` SourceOutcome; that, and
not an empty record list, is what leads to `could_not_verify`.
"""

from __future__ import annotations

from datetime import timedelta

from temporalio import activity
from temporalio.common import RetryPolicy
from temporalio.exceptions import ApplicationError

from src.lookup.arxiv import ArxivClient, normalise_arxiv_id
from src.lookup.crossref import CrossrefClient
from src.lookup.dblp import DblpClient
from src.lookup.errors import SourceError
from src.lookup.openalex import OpenAlexClient
from src.lookup.models import ReferenceQuery, SourceOutcome, normalise_doi

# Per source: how long one attempt may take, and how often to retry. Crossref allows 3 searches
# per second in the polite pool, so retries start after 1 s and back off.
CROSSREF_START_TO_CLOSE = timedelta(seconds=30)
CROSSREF_RETRY_POLICY = RetryPolicy(
    initial_interval=timedelta(seconds=1),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(seconds=30),
    maximum_attempts=4,
    non_retryable_error_types=["bad_request", "blocked"],
)


# OpenAlex allows 30 requests/s with a key; a spent daily budget also answers 429, and its
# retries then end in a failed outcome (could_not_verify), not in a wrong "none found".
OPENALEX_START_TO_CLOSE = timedelta(seconds=30)
OPENALEX_RETRY_POLICY = RetryPolicy(
    initial_interval=timedelta(seconds=1),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(seconds=30),
    maximum_attempts=4,
    non_retryable_error_types=["bad_request", "blocked"],
)


# arXiv allows one request every 3 s; retries start after that, and the client spaces requests.
ARXIV_START_TO_CLOSE = timedelta(seconds=60)
ARXIV_RETRY_POLICY = RetryPolicy(
    initial_interval=timedelta(seconds=3),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(seconds=60),
    maximum_attempts=4,
    non_retryable_error_types=["bad_request", "blocked"],
)


# DBLP publishes no limit; the client spaces requests by 1 s, retries start after 2 s.
DBLP_START_TO_CLOSE = timedelta(seconds=30)
DBLP_RETRY_POLICY = RetryPolicy(
    initial_interval=timedelta(seconds=2),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(seconds=60),
    maximum_attempts=4,
    non_retryable_error_types=["bad_request", "blocked"],
)


def _temporal_error(error: SourceError) -> ApplicationError:
    return ApplicationError(
        str(error),
        type=error.error_type,
        non_retryable=not error.retryable,
        next_retry_delay=error.retry_after,
    )


@activity.defn
async def crossref_lookup_doi(query: ReferenceQuery) -> SourceOutcome:
    """Ask Crossref for the reference's DOI. Skipped when the reference has no DOI."""
    doi = normalise_doi(query.doi)
    if not doi:
        return SourceOutcome(source="crossref", query="doi:", status="skipped", error="no DOI")
    if doi.startswith("10.48550/"):
        return SourceOutcome(source="crossref", query=f"doi:{doi}", status="skipped", error="arXiv DOI (DataCite), not in Crossref")
    activity.logger.info(f"Crossref DOI lookup for {query.reference_id}: {doi}")
    try:
        records = await CrossrefClient().lookup_doi(doi)
    except SourceError as error:
        raise _temporal_error(error) from error
    return SourceOutcome(source="crossref", query=f"doi:{doi}", status="answered", records=records)


@activity.defn
async def crossref_search(query: ReferenceQuery) -> SourceOutcome:
    """Search Crossref with the reference as printed (or its title and authors)."""
    text = " ".join(query.raw_text.split()) or " ".join(filter(None, [query.title, *query.author_surnames]))
    if not text:
        return SourceOutcome(source="crossref", query="bibliographic:", status="skipped", error="no reference text or title")
    activity.logger.info(f"Crossref search for {query.reference_id}")
    try:
        records = await CrossrefClient().search(text)
    except SourceError as error:
        raise _temporal_error(error) from error
    return SourceOutcome(source="crossref", query=f"bibliographic:{text}", status="answered", records=records)


@activity.defn
async def openalex_lookup_id(query: ReferenceQuery) -> SourceOutcome:
    """Ask OpenAlex for the reference's best identifier: DOI, else arXiv ID, else PMID."""
    for id_kind, value in (("doi", normalise_doi(query.doi)), ("arxiv", query.arxiv_id), ("pmid", query.pmid)):
        if value:
            break
    else:
        return SourceOutcome(source="openalex", query="id:", status="skipped", error="no DOI, arXiv ID or PMID")
    activity.logger.info(f"OpenAlex {id_kind} lookup for {query.reference_id}: {value}")
    try:
        records = await OpenAlexClient().lookup(id_kind, value)
    except SourceError as error:
        raise _temporal_error(error) from error
    return SourceOutcome(source="openalex", query=f"{id_kind}:{value}", status="answered", records=records)


@activity.defn
async def openalex_search(query: ReferenceQuery) -> SourceOutcome:
    """Search OpenAlex by title; without a title, by the reference as printed."""
    text = " ".join((query.title or "").split()) or " ".join(query.raw_text.split())
    if not text:
        return SourceOutcome(source="openalex", query="search:", status="skipped", error="no title or reference text")
    activity.logger.info(f"OpenAlex search for {query.reference_id}")
    try:
        records = await OpenAlexClient().search(text)
    except SourceError as error:
        raise _temporal_error(error) from error
    return SourceOutcome(source="openalex", query=f"search:{text}", status="answered", records=records)


@activity.defn
async def arxiv_lookup_id(query: ReferenceQuery) -> SourceOutcome:
    """Ask arXiv for the reference's arXiv ID (also taken from arXiv's DOI, 10.48550/arXiv.<id>)."""
    doi = normalise_doi(query.doi)
    arxiv_id = normalise_arxiv_id(query.arxiv_id) or (normalise_arxiv_id(doi) if doi and doi.startswith("10.48550/arxiv.") else None)
    if not arxiv_id:
        return SourceOutcome(source="arxiv", query="id:", status="skipped", error="no arXiv ID")
    activity.logger.info(f"arXiv lookup for {query.reference_id}: {arxiv_id}")
    try:
        records = await ArxivClient().lookup(arxiv_id)
    except SourceError as error:
        raise _temporal_error(error) from error
    return SourceOutcome(source="arxiv", query=f"id:{arxiv_id}", status="answered", records=records)


@activity.defn
async def arxiv_search(query: ReferenceQuery) -> SourceOutcome:
    """Search arXiv by title. Skipped without a title: arXiv's search does not suit printed references."""
    title = " ".join((query.title or "").split())
    if not title:
        return SourceOutcome(source="arxiv", query="title:", status="skipped", error="no title")
    activity.logger.info(f"arXiv search for {query.reference_id}")
    try:
        records = await ArxivClient().search(title)
    except SourceError as error:
        raise _temporal_error(error) from error
    return SourceOutcome(source="arxiv", query=f"title:{title}", status="answered", records=records)


@activity.defn
async def dblp_search(query: ReferenceQuery) -> SourceOutcome:
    """Search DBLP by title (DBLP has no DOI lookup). Skipped without a title."""
    title = " ".join((query.title or "").split())
    if not title:
        return SourceOutcome(source="dblp", query="title:", status="skipped", error="no title")
    activity.logger.info(f"DBLP search for {query.reference_id}")
    try:
        records = await DblpClient().search(title)
    except SourceError as error:
        raise _temporal_error(error) from error
    return SourceOutcome(source="dblp", query=f"title:{title}", status="answered", records=records)
