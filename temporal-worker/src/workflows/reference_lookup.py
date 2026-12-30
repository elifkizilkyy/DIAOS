"""
ReferenceLookupWorkflow (#15): runs the paper finder for one reference as Temporal activities.

Each lookup runs with its source's timeout and retry policy. One that still fails after all
retries becomes a `failed` SourceOutcome with its error type, never a silent empty answer: that
is what later separates `could_not_verify` from `not_found` (REQ-F-04).

Which sources are asked is a workflow argument (default: Crossref, OpenAlex, arXiv), not an
environment variable, because workflow code must give the same result on every replay.
The verifier workflow (#27) will call `run_lookup` and `find_paper` the same way, per reference.
"""

from __future__ import annotations

from datetime import timedelta
from typing import get_args

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError, ApplicationError, RetryState
from temporalio.exceptions import TimeoutError as TemporalTimeoutError

with workflow.unsafe.imports_passed_through():
    from src.activities import lookup_activities as activities
    from src.lookup.finder import DEFAULT_ENABLED, ID_LOOKUPS, SEARCHES, find_paper
    from src.lookup.models import ErrorType, LookupResult, ReferenceQuery, Source, SourceOutcome

ACTIVITIES = {
    "crossref_lookup_doi": activities.crossref_lookup_doi,
    "crossref_search": activities.crossref_search,
    "openalex_lookup_id": activities.openalex_lookup_id,
    "openalex_search": activities.openalex_search,
    "arxiv_lookup_id": activities.arxiv_lookup_id,
    "arxiv_search": activities.arxiv_search,
    "dblp_search": activities.dblp_search,
}
SOURCE_OF: dict[str, Source] = {**ID_LOOKUPS, **SEARCHES}
POLICIES: dict[Source, tuple[timedelta, RetryPolicy]] = {
    "crossref": (activities.CROSSREF_START_TO_CLOSE, activities.CROSSREF_RETRY_POLICY),
    "openalex": (activities.OPENALEX_START_TO_CLOSE, activities.OPENALEX_RETRY_POLICY),
    "arxiv": (activities.ARXIV_START_TO_CLOSE, activities.ARXIV_RETRY_POLICY),
    "dblp": (activities.DBLP_START_TO_CLOSE, activities.DBLP_RETRY_POLICY),
}
KNOWN_ERROR_TYPES = set(get_args(ErrorType))
WHY_IT_STOPPED = {
    RetryState.NON_RETRYABLE_FAILURE: "not retryable",
    RetryState.MAXIMUM_ATTEMPTS_REACHED: "gave up after all attempts",
    RetryState.TIMEOUT: "ran out of time",
}


def why_it_stopped(error: ActivityError) -> str:
    """Why Temporal stopped retrying a lookup, for the log."""
    return WHY_IT_STOPPED.get(error.retry_state, f"stopped ({error.retry_state.name if error.retry_state else 'unknown'})")


def failed_outcome(name: str, error: ActivityError) -> SourceOutcome:
    """The outcome of a lookup that failed for good, with the error type the client gave."""
    cause = error.cause
    if isinstance(cause, ApplicationError) and cause.type in KNOWN_ERROR_TYPES:
        error_type, message = cause.type, cause.message
    elif isinstance(cause, TemporalTimeoutError):
        error_type, message = "timeout", f"activity timed out ({cause.type.name if cause.type else 'timeout'})"
    else:
        # Not a source error (e.g. a bug in a client): still failed, never "none found".
        error_type, message = "bad_response", f"{type(cause).__name__}: {cause}"
    return SourceOutcome(source=SOURCE_OF[name], query=name, status="failed", error_type=error_type, error=message)


async def run_lookup(name: str, query: ReferenceQuery) -> SourceOutcome:
    """Run one lookup activity with its source's policy; a final failure becomes a failed outcome."""
    timeout, policy = POLICIES[SOURCE_OF[name]]
    try:
        return await workflow.execute_activity(ACTIVITIES[name], query, start_to_close_timeout=timeout, retry_policy=policy)
    except ActivityError as error:
        workflow.logger.warning(f"{name} failed for good for {query.reference_id}: {why_it_stopped(error)} ({error.cause})")
        return failed_outcome(name, error)


@workflow.defn
class ReferenceLookupWorkflow:
    """Look one reference up in the literature sources and return what each one answered."""

    @workflow.run
    async def run(self, query: ReferenceQuery, sources: list[str] | None = None) -> LookupResult:
        enabled = frozenset(sources) if sources else DEFAULT_ENABLED
        workflow.logger.info(f"Looking up {query.reference_id} in {sorted(enabled)}")
        return await find_paper(query, run_lookup, enabled)
