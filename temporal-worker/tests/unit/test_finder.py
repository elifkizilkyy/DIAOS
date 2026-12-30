"""
The paper finder (#15): which sources are asked, in which order, when it stops, and how a lookup
that fails for good is recorded. The finder logic runs with a fake `run`; one test at the end runs
the real workflow on Temporal's test server (marked `temporal`, skipped in CI).
"""

import asyncio
import uuid

import pytest
from temporalio import activity
from temporalio.exceptions import ActivityError, ApplicationError, RetryState, TimeoutType
from temporalio.exceptions import TimeoutError as TemporalTimeoutError

from src.lookup.finder import find_paper, id_lookups, searches, same_identifier
from src.lookup.models import ReferenceQuery, SourceOutcome, SourceRecord
from src.workflows.reference_lookup import SOURCE_OF, failed_outcome, why_it_stopped

ALL_FOUR = frozenset({"crossref", "openalex", "arxiv", "dblp"})
DEFAULT = frozenset({"crossref", "openalex", "arxiv"})


def record(source, doi=None, arxiv_id=None):
    return SourceRecord(source=source, source_id="x", title="T", authors=[], year=2017, doi=doi, arxiv_id=arxiv_id, venue=None, url=None, raw={})


def reference(**fields):
    return ReferenceQuery(reference_id="b7", raw_text=fields.pop("raw_text", "Vaswani et al. Attention is all you need. 2017"), **fields)


class FakeSources:
    """Answers like the sources would; `answers` maps an activity name to its records or an outcome."""

    def __init__(self, answers=None):
        self.answers = answers or {}
        self.calls = []

    async def run(self, name, query):
        self.calls.append(name)
        answer = self.answers.get(name, [])
        if isinstance(answer, SourceOutcome):
            return answer
        return SourceOutcome(source=SOURCE_OF[name], query=name, status="answered", records=answer)


def find(query, sources, enabled=DEFAULT):
    return asyncio.run(find_paper(query, sources.run, enabled))


def by_source(result):
    return {(outcome.source, outcome.query): outcome for outcome in result.outcomes}


# --- the plan --------------------------------------------------------------------------------


@pytest.mark.unit
def test_a_doi_is_looked_up_in_crossref_and_openalex():
    assert id_lookups(reference(doi="10.1038/nature14539"), DEFAULT) == ["crossref_lookup_doi", "openalex_lookup_id"]


@pytest.mark.unit
def test_an_arxiv_id_or_arxiv_doi_is_looked_up_in_openalex_and_arxiv_not_crossref():
    assert id_lookups(reference(arxiv_id="1706.03762v5"), DEFAULT) == ["openalex_lookup_id", "arxiv_lookup_id"]
    assert id_lookups(reference(doi="10.48550/arXiv.1706.03762"), DEFAULT) == ["openalex_lookup_id", "arxiv_lookup_id"]


@pytest.mark.unit
def test_searches_need_a_title_except_crossref_and_openalex_which_take_the_printed_reference():
    assert searches(reference(title="Attention"), ALL_FOUR) == ["crossref_search", "openalex_search", "arxiv_search", "dblp_search"]
    assert searches(reference(), ALL_FOUR) == ["crossref_search", "openalex_search"]
    assert searches(reference(title="Attention"), DEFAULT) == ["crossref_search", "openalex_search", "arxiv_search"]


@pytest.mark.unit
def test_the_same_identifier_is_compared_after_normalising():
    assert same_identifier(record("crossref", doi="10.1038/nature14539"), reference(doi="https://doi.org/10.1038/NATURE14539"))
    assert same_identifier(record("arxiv", arxiv_id="1706.03762"), reference(arxiv_id="arXiv:1706.03762v5"))
    assert not same_identifier(record("crossref", doi="10.1038/other"), reference(doi="10.1038/nature14539"))
    assert not same_identifier(record("arxiv", arxiv_id="1706.03763"), reference(arxiv_id="1706.03762"))


# --- running it ------------------------------------------------------------------------------


@pytest.mark.unit
def test_an_identifier_hit_stops_early_and_records_the_searches_as_skipped():
    sources = FakeSources({"crossref_lookup_doi": [record("crossref", doi="10.1038/nature14539")]})
    result = find(reference(doi="10.1038/nature14539", title="Deep learning"), sources)

    assert sources.calls == ["crossref_lookup_doi", "openalex_lookup_id"]
    outcomes = by_source(result)
    skipped = [outcome for outcome in result.outcomes if outcome.status == "skipped"]
    assert {(o.source, o.query) for o in skipped} >= {("crossref", "crossref_search"), ("openalex", "openalex_search"), ("arxiv", "arxiv_search")}
    assert "own identifier" in outcomes[("arxiv", "arxiv_search")].error
    assert outcomes[("dblp", "")].error.startswith("disabled")


@pytest.mark.unit
def test_without_an_identifier_hit_every_enabled_source_is_searched():
    sources = FakeSources({"crossref_lookup_doi": [record("crossref", doi="10.1038/something-else")]})
    find(reference(doi="10.1038/nature14539", title="Deep learning"), sources)
    assert sources.calls == ["crossref_lookup_doi", "openalex_lookup_id", "crossref_search", "openalex_search", "arxiv_search"]


@pytest.mark.unit
def test_a_failed_identifier_lookup_never_stops_the_search():
    failed = SourceOutcome(source="crossref", query="crossref_lookup_doi", status="failed", error_type="timeout", error="t")
    sources = FakeSources({"crossref_lookup_doi": failed, "openalex_lookup_id": failed})
    result = find(reference(doi="10.1038/nature14539", title="Deep learning"), sources)

    assert "crossref_search" in sources.calls
    assert by_source(result)[("crossref", "crossref_lookup_doi")].status == "failed"


@pytest.mark.unit
def test_every_source_appears_in_the_result_with_a_reason_when_not_asked():
    sources = FakeSources()
    result = find(reference(), sources)  # no identifier, no title: only the printed reference

    assert sources.calls == ["crossref_search", "openalex_search"]
    outcomes = by_source(result)
    assert outcomes[("arxiv", "")].status == "skipped"
    assert outcomes[("arxiv", "")].error.startswith("nothing to ask")
    assert outcomes[("dblp", "")].error.startswith("disabled")
    assert {outcome.source for outcome in result.outcomes} == ALL_FOUR


@pytest.mark.unit
def test_dblp_can_be_switched_back_on():
    sources = FakeSources()
    find(reference(title="Attention"), sources, enabled=ALL_FOUR)
    assert "dblp_search" in sources.calls


# --- a lookup that fails for good ------------------------------------------------------------


def activity_error(cause, retry_state=None):
    error = ActivityError("activity failed", scheduled_event_id=1, started_event_id=2, identity="w", activity_type="x", activity_id="1", retry_state=retry_state)
    error.__cause__ = cause
    return error


@pytest.mark.unit
def test_a_final_failure_keeps_the_error_type_the_client_gave():
    outcome = failed_outcome("dblp_search", activity_error(ApplicationError("turned away", type="blocked", non_retryable=True)))
    assert (outcome.source, outcome.status, outcome.error_type, outcome.error) == ("dblp", "failed", "blocked", "turned away")


@pytest.mark.unit
def test_an_activity_timeout_is_a_timeout_and_anything_else_still_a_failure():
    timed_out = failed_outcome("arxiv_search", activity_error(TemporalTimeoutError("t", type=TimeoutType.START_TO_CLOSE, last_heartbeat_details=[])))
    crashed = failed_outcome("crossref_search", activity_error(ApplicationError("boom", type="KeyError")))
    assert (timed_out.error_type, timed_out.status) == ("timeout", "failed")
    assert (crashed.error_type, crashed.status) == ("bad_response", "failed")
    assert "KeyError" in crashed.error or "boom" in crashed.error


@pytest.mark.unit
def test_the_log_says_why_retrying_stopped():
    blocked = ApplicationError("turned away", type="blocked", non_retryable=True)
    assert why_it_stopped(activity_error(blocked, RetryState.NON_RETRYABLE_FAILURE)) == "not retryable"
    assert why_it_stopped(activity_error(blocked, RetryState.MAXIMUM_ATTEMPTS_REACHED)) == "gave up after all attempts"
    assert why_it_stopped(activity_error(blocked, RetryState.TIMEOUT)) == "ran out of time"
    assert why_it_stopped(activity_error(blocked)) == "stopped (unknown)"


# --- the real workflow on Temporal's test server ----------------------------------------------


@activity.defn(name="crossref_lookup_doi")
async def crossref_finds_it(query: ReferenceQuery) -> SourceOutcome:
    return SourceOutcome(source="crossref", query="doi:" + query.doi, status="answered", records=[record("crossref", doi=query.doi)])


@activity.defn(name="openalex_lookup_id")
async def openalex_is_down(query: ReferenceQuery) -> SourceOutcome:
    raise ApplicationError("server error (503)", type="server_error")


@pytest.mark.temporal
@pytest.mark.asyncio
async def test_workflow_records_a_retried_failure_and_stops_on_the_identifier_hit():
    from temporalio.testing import WorkflowEnvironment
    from temporalio.worker import Worker

    from src.workflows.reference_lookup import ReferenceLookupWorkflow

    async with await WorkflowEnvironment.start_time_skipping() as env:
        async with Worker(env.client, task_queue="lookup-test", workflows=[ReferenceLookupWorkflow], activities=[crossref_finds_it, openalex_is_down]):
            result = await env.client.execute_workflow(
                ReferenceLookupWorkflow.run,
                args=[reference(doi="10.1038/nature14539", title="Deep learning"), None],
                id=f"lookup-{uuid.uuid4()}",
                task_queue="lookup-test",
            )

    outcomes = {(outcome.source, outcome.query): outcome for outcome in result.outcomes}
    assert outcomes[("crossref", "doi:10.1038/nature14539")].status == "answered"
    failed = outcomes[("openalex", "openalex_lookup_id")]
    assert (failed.status, failed.error_type) == ("failed", "server_error")  # after 4 attempts
    assert outcomes[("arxiv", "arxiv_search")].status == "skipped"
