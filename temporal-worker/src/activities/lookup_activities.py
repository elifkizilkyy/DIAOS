"""
Lookup activities: one question to one source about one reference (#15).

Each activity raises when the source cannot answer, so Temporal retries it (REQ-R-05, CLAUDE.md):
- retryable errors (timeout, rate_limited, server_error, unreachable, bad_response) are retried
  under the source's retry policy; a 429's Retry-After sets the next delay;
- bad_request is non-retryable: the same request fails the same way.

The workflow turns a failure that survives all retries into a `failed` SourceOutcome; that, and
not an empty record list, is what leads to `could_not_verify`.
"""

from __future__ import annotations

from datetime import timedelta

from temporalio import activity
from temporalio.common import RetryPolicy
from temporalio.exceptions import ApplicationError

from src.lookup.crossref import CrossrefClient
from src.lookup.errors import SourceError
from src.lookup.models import ReferenceQuery, SourceOutcome, normalise_doi

# Per source: how long one attempt may take, and how often to retry. Crossref allows 3 searches
# per second in the polite pool, so retries start after 1 s and back off.
CROSSREF_START_TO_CLOSE = timedelta(seconds=30)
CROSSREF_RETRY_POLICY = RetryPolicy(
    initial_interval=timedelta(seconds=1),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(seconds=30),
    maximum_attempts=4,
    non_retryable_error_types=["bad_request"],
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
