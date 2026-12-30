"""
Crossref client and its activities (#15).

A local server stands in for Crossref (same answer format), so the tests need no network. Error
cases use the fault injection (#14), so each fault scenario is checked against the error type the
evaluation will count.
"""

import asyncio
import http.server
import json
import threading
from urllib.parse import parse_qs, urlsplit

import pytest
from temporalio.exceptions import ApplicationError
from temporalio.testing import ActivityEnvironment

from src.activities.lookup_activities import crossref_lookup_doi, crossref_search
from src.lookup.crossref import CrossrefClient
from src.lookup.errors import SourceError
from src.lookup.models import ReferenceQuery
from src.reliability.faults import config_from_dict, fault_injection

DEEP_LEARNING = {
    "DOI": "10.1038/NATURE14539",
    "title": ["Deep learning"],
    "author": [
        {"given": "Yann", "family": "LeCun", "sequence": "first"},
        {"given": "Yoshua", "family": "Bengio", "sequence": "additional"},
        {"given": "Geoffrey", "family": "Hinton", "sequence": "additional"},
    ],
    "container-title": ["Nature"],
    "issued": {"date-parts": [[2015, 5, 27]]},
    "URL": "http://dx.doi.org/10.1038/nature14539",
    "type": "journal-article",
}
PROCEEDINGS_PAPER = {
    "DOI": "10.1145/3292500.3330701",
    "title": ["An example proceedings paper"],
    "author": [{"name": "The DIAOS Consortium"}],
    "event": {"name": "KDD '19"},
    "published-online": {"date-parts": [[2019, 7, 25]]},
    "type": "proceedings-article",
}


class FakeCrossref(http.server.BaseHTTPRequestHandler):
    requests: list[dict] = []

    def do_GET(self):
        parts = urlsplit(self.path)
        params = {key: values[0] for key, values in parse_qs(parts.query).items()}
        FakeCrossref.requests.append({"path": parts.path, "params": params, "user_agent": self.headers.get("User-Agent")})
        if parts.path == "/works/10.1038/nature14539":
            return self._json({"status": "ok", "message-type": "work", "message": DEEP_LEARNING})
        if parts.path.startswith("/works/"):
            return self._json({"status": "failed", "message": [{"message": "Resource not found."}]}, status=404)
        if parts.path == "/works":
            text = params.get("query.bibliographic", "")
            if "bad request" in text:
                return self._json({"status": "failed", "message": [{"type": "validation-failure"}]}, status=400)
            if "no such paper anywhere" in text:
                return self._json({"status": "ok", "message": {"total-results": 0, "items": []}})
            items = [DEEP_LEARNING, PROCEEDINGS_PAPER] * 4
            return self._json({"status": "ok", "message": {"total-results": 1234, "items": items[: int(params.get("rows", 20))]}})
        self._json({"status": "failed"}, status=404)

    def _json(self, body, status=200):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def crossref_url():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeCrossref)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


@pytest.fixture
def crossref(crossref_url, monkeypatch):
    monkeypatch.setenv("CROSSREF_BASE_URL", crossref_url)
    monkeypatch.setenv("CONTACT_EMAIL", "team@example.org")
    FakeCrossref.requests.clear()
    return CrossrefClient()


def faults(*rules):
    return config_from_dict({"seed": 1, "rules": list(rules)})


def run(coroutine):
    return asyncio.run(coroutine)


# --- answers ---------------------------------------------------------------------------------


@pytest.mark.unit
def test_doi_lookup_returns_the_record_in_the_common_format(crossref):
    [record] = run(crossref.lookup_doi("https://doi.org/10.1038/NATURE14539"))

    assert (record.source, record.source_id, record.doi) == ("crossref", "10.1038/nature14539", "10.1038/nature14539")
    assert record.title == "Deep learning"
    assert record.authors == ["LeCun", "Bengio", "Hinton"]
    assert (record.year, record.venue) == (2015, "Nature")
    assert record.url == "https://doi.org/10.1038/nature14539"
    assert record.raw == DEEP_LEARNING
    assert FakeCrossref.requests[-1]["path"] == "/works/10.1038/nature14539"


@pytest.mark.unit
def test_an_unknown_doi_is_an_answer_with_no_records(crossref):
    assert run(crossref.lookup_doi("10.9999/does-not-exist")) == []


@pytest.mark.unit
def test_search_sends_the_printed_reference_and_returns_at_most_five_candidates(crossref):
    records = run(crossref.search("LeCun Y,  Bengio Y, Hinton G.\n Deep learning. Nature 2015"))

    assert len(records) == 5
    assert records[0].title == "Deep learning"
    sent = FakeCrossref.requests[-1]["params"]
    assert sent["query.bibliographic"] == "LeCun Y, Bengio Y, Hinton G. Deep learning. Nature 2015"
    assert sent["rows"] == "5"


@pytest.mark.unit
def test_proceedings_without_journal_title_use_the_event_and_named_authors(crossref):
    second = run(crossref.search("example proceedings"))[1]
    assert (second.venue, second.year, second.authors) == ("KDD '19", 2019, ["The DIAOS Consortium"])


@pytest.mark.unit
def test_a_search_with_no_results_is_an_answer_with_no_records(crossref):
    assert run(crossref.search("no such paper anywhere")) == []


@pytest.mark.unit
def test_the_contact_address_goes_with_every_request(crossref):
    run(crossref.lookup_doi("10.1038/nature14539"))
    request = FakeCrossref.requests[-1]
    assert request["params"]["mailto"] == "team@example.org"
    assert "mailto:team@example.org" in request["user_agent"]


# --- failures, injected as in the fault scenarios ----------------------------------------------


@pytest.mark.unit
@pytest.mark.parametrize(
    "fault, error_type",
    [
        ("timeout", "timeout"),
        ("connection_error", "unreachable"),
        ("http_429", "rate_limited"),
        ("http_503", "server_error"),
        ("http_500", "server_error"),
        ("truncated_body", "bad_response"),
    ],
)
def test_each_fault_becomes_a_retryable_error_of_its_type(crossref, fault, error_type):
    with fault_injection(faults({"scenario": "S2", "fault": fault})):
        with pytest.raises(SourceError) as raised:
            run(crossref.lookup_doi("10.1038/nature14539"))
    assert raised.value.error_type == error_type
    assert raised.value.retryable


@pytest.mark.unit
def test_a_rate_limit_passes_on_the_retry_after_hint(crossref):
    with fault_injection(faults({"fault": "http_429"})):
        with pytest.raises(SourceError) as raised:
            run(crossref.search("deep learning"))
    assert raised.value.retry_after.total_seconds() == 1


@pytest.mark.unit
def test_an_emptied_search_answer_is_an_error_not_none_found(crossref):
    """S3: the body still says 1234 results but the items are gone. That must not read as 'none'."""
    with fault_injection(faults({"scenario": "S3", "fault": "empty_result"})):
        with pytest.raises(SourceError) as raised:
            run(crossref.search("deep learning"))
    assert raised.value.error_type == "bad_response"


@pytest.mark.unit
def test_a_refused_request_is_not_retryable(crossref):
    with pytest.raises(SourceError) as raised:
        run(crossref.search("bad request"))
    assert raised.value.error_type == "bad_request"
    assert not raised.value.retryable


# --- activities ------------------------------------------------------------------------------


def reference(**fields):
    return ReferenceQuery(reference_id="b1", raw_text=fields.pop("raw_text", "LeCun et al. Deep learning. Nature 2015"), **fields)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_doi_activity_answers_with_the_record(crossref):
    outcome = await ActivityEnvironment().run(crossref_lookup_doi, reference(doi="10.1038/nature14539"))
    assert (outcome.source, outcome.status, outcome.query) == ("crossref", "answered", "doi:10.1038/nature14539")
    assert [record.title for record in outcome.records] == ["Deep learning"]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_doi_activity_skips_references_without_a_crossref_doi(crossref):
    no_doi = await ActivityEnvironment().run(crossref_lookup_doi, reference())
    arxiv_doi = await ActivityEnvironment().run(crossref_lookup_doi, reference(doi="10.48550/arXiv.1706.03762"))
    assert (no_doi.status, arxiv_doi.status) == ("skipped", "skipped")
    assert FakeCrossref.requests == []


@pytest.mark.unit
@pytest.mark.asyncio
async def test_search_activity_falls_back_to_title_and_authors(crossref):
    outcome = await ActivityEnvironment().run(crossref_search, reference(raw_text=" ", title="Deep learning", author_surnames=["LeCun"]))
    assert outcome.query == "bibliographic:Deep learning LeCun"
    assert outcome.status == "answered"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_activity_raises_retryable_temporal_errors_with_the_error_type(crossref):
    with fault_injection(faults({"fault": "http_503"})):
        with pytest.raises(ApplicationError) as raised:
            await ActivityEnvironment().run(crossref_search, reference())
    assert raised.value.type == "server_error"
    assert not raised.value.non_retryable


@pytest.mark.unit
@pytest.mark.asyncio
async def test_activity_marks_a_refused_request_non_retryable(crossref):
    with pytest.raises(ApplicationError) as raised:
        await ActivityEnvironment().run(crossref_search, reference(raw_text="bad request"))
    assert raised.value.type == "bad_request"
    assert raised.value.non_retryable
