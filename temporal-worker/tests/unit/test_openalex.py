"""
OpenAlex client and its activities (#15).

A local server stands in for OpenAlex (same answer format), so the tests need no network and no
key. Error cases use the fault injection (#14).
"""

import asyncio
import http.server
import json
import threading
from urllib.parse import parse_qs, unquote, urlsplit

import pytest
from temporalio.exceptions import ApplicationError
from temporalio.testing import ActivityEnvironment

from src.activities.lookup_activities import openalex_lookup_id, openalex_search
from src.lookup.errors import SourceError
from src.lookup.models import ReferenceQuery
from src.lookup.openalex import MAX_SEARCH_CHARS, OpenAlexClient
from src.reliability.faults import config_from_dict, fault_injection


def authorship(name):
    return {"author_position": "middle", "author": {"id": "https://openalex.org/A1", "display_name": name}}


DEEP_LEARNING = {
    "id": "https://openalex.org/W0000000001",
    "doi": "https://doi.org/10.1038/NATURE14539",
    "title": "Deep learning",
    "display_name": "Deep learning",
    "publication_year": 2015,
    "type": "article",
    "authorships": [authorship("Yann LeCun"), authorship("Yoshua Bengio"), authorship("Geoffrey E. Hinton")],
    "primary_location": {"source": {"display_name": "Nature"}, "landing_page_url": "https://doi.org/10.1038/nature14539"},
    "locations": [{"landing_page_url": "https://doi.org/10.1038/nature14539"}],
    "ids": {"openalex": "https://openalex.org/W0000000001", "doi": "https://doi.org/10.1038/nature14539", "pmid": "https://pubmed.ncbi.nlm.nih.gov/26017442"},
}
ATTENTION = {
    "id": "https://openalex.org/W0000000002",
    "doi": "https://doi.org/10.48550/arxiv.1706.03762",
    "title": "Attention Is All You Need",
    "publication_year": 2017,
    "authorships": [authorship("Ashish Vaswani"), authorship("Noam Shazeer")],
    "primary_location": {"source": {"display_name": "arXiv (Cornell University)"}},
    "locations": [],
}
PUBLISHED_WITH_PREPRINT = {
    "id": "https://openalex.org/W0000000003",
    "doi": "https://doi.org/10.1000/journal.1",
    "title": "A journal paper with an arXiv preprint",
    "publication_year": 2020,
    "authorships": [{"raw_author_name": "Jane Doe"}],
    "primary_location": {"source": None},
    "locations": [{"landing_page_url": "https://doi.org/10.1000/journal.1"}, {"pdf_url": "https://arxiv.org/pdf/2001.01234v3.pdf"}],
}


class FakeOpenAlex(http.server.BaseHTTPRequestHandler):
    requests: list[dict] = []

    def do_GET(self):
        parts = urlsplit(self.path)
        path = unquote(parts.path)
        params = {key: values[0] for key, values in parse_qs(parts.query).items()}
        FakeOpenAlex.requests.append({"path": path, "params": params, "authorization": self.headers.get("Authorization")})
        if path == "/works/doi:10.1038/nature14539":
            return self._json(DEEP_LEARNING)
        if path == "/works/arxiv:1706.03762":
            return self._json(ATTENTION)
        if path.startswith("/works/"):
            return self._json({"error": "Not Found", "message": "not found"}, status=404)
        if path == "/works":
            text = params.get("search", "")
            if "bad request" in text:
                return self._json({"error": "Invalid query parameters", "message": "Search query too long"}, status=400)
            if "budget spent" in text:
                return self._json({"error": "Rate limit exceeded", "reason": "daily_budget"}, status=429, headers={"X-RateLimit-Reset": "3600"})
            if "no such paper anywhere" in text:
                return self._json({"meta": {"count": 0}, "results": []})
            works = [DEEP_LEARNING, ATTENTION, PUBLISHED_WITH_PREPRINT] * 3
            return self._json({"meta": {"count": 4321}, "results": works[: int(params.get("per_page", 25))]})
        self._json({"error": "Not Found"}, status=404)

    def _json(self, body, status=200, headers=None):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def openalex_url():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeOpenAlex)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


@pytest.fixture
def openalex(openalex_url, monkeypatch):
    monkeypatch.setenv("OPENALEX_BASE_URL", openalex_url)
    monkeypatch.setenv("OPENALEX_API_KEY", "test-key-123")
    FakeOpenAlex.requests.clear()
    return OpenAlexClient()


def faults(*rules):
    return config_from_dict({"seed": 1, "rules": list(rules)})


def run(coroutine):
    return asyncio.run(coroutine)


# --- answers ---------------------------------------------------------------------------------


@pytest.mark.unit
def test_doi_lookup_returns_the_record_in_the_common_format(openalex):
    [record] = run(openalex.lookup("doi", "https://doi.org/10.1038/NATURE14539"))

    assert (record.source, record.source_id, record.doi) == ("openalex", "W0000000001", "10.1038/nature14539")
    assert (record.title, record.year, record.venue) == ("Deep learning", 2015, "Nature")
    assert record.authors == ["LeCun", "Bengio", "Hinton"]
    assert record.arxiv_id is None
    assert record.url == "https://doi.org/10.1038/nature14539"
    assert record.raw == DEEP_LEARNING
    assert FakeOpenAlex.requests[-1]["path"] == "/works/doi:10.1038/nature14539"


@pytest.mark.unit
def test_an_arxiv_id_finds_the_preprint_and_its_id_is_read_back_from_arxivs_doi(openalex):
    [record] = run(openalex.lookup("arxiv", "1706.03762"))
    assert (record.arxiv_id, record.doi, record.title) == ("1706.03762", "10.48550/arxiv.1706.03762", "Attention Is All You Need")


@pytest.mark.unit
def test_an_arxiv_location_gives_the_arxiv_id_of_a_published_paper(openalex):
    third = run(openalex.search("anything"))[2]
    assert (third.arxiv_id, third.doi, third.venue, third.authors) == ("2001.01234", "10.1000/journal.1", None, ["Doe"])


@pytest.mark.unit
def test_an_unknown_id_is_an_answer_with_no_records(openalex):
    assert run(openalex.lookup("pmid", "99999999")) == []
    assert run(openalex.lookup("doi", "10.9999/does-not-exist")) == []


@pytest.mark.unit
def test_search_asks_for_five_candidates_with_only_the_needed_fields(openalex):
    records = run(openalex.search("  Deep   learning "))

    assert len(records) == 5
    sent = FakeOpenAlex.requests[-1]["params"]
    assert (sent["search"], sent["per_page"]) == ("Deep learning", "5")
    assert "authorships" in sent["select"]


@pytest.mark.unit
def test_the_key_travels_in_a_header_never_in_the_url(openalex):
    run(openalex.lookup("doi", "10.1038/nature14539"))
    request = FakeOpenAlex.requests[-1]
    assert request["authorization"] == "Bearer test-key-123"
    assert "api_key" not in request["params"]
    assert "test-key-123" not in json.dumps(request["params"])


@pytest.mark.unit
def test_a_search_with_no_results_is_an_answer_with_no_records(openalex):
    assert run(openalex.search("no such paper anywhere")) == []


@pytest.mark.unit
def test_very_long_search_text_is_shortened(openalex):
    run(openalex.search("word " * 200))
    assert len(FakeOpenAlex.requests[-1]["params"]["search"]) <= MAX_SEARCH_CHARS


# --- failures ---------------------------------------------------------------------------------


@pytest.mark.unit
@pytest.mark.parametrize(
    "fault, error_type",
    [
        ("timeout", "timeout"),
        ("connection_error", "unreachable"),
        ("http_429", "rate_limited"),
        ("http_503", "server_error"),
        ("truncated_body", "bad_response"),
    ],
)
def test_each_fault_becomes_a_retryable_error_of_its_type(openalex, fault, error_type):
    with fault_injection(faults({"scenario": "S2", "fault": fault})):
        with pytest.raises(SourceError) as raised:
            run(openalex.lookup("doi", "10.1038/nature14539"))
    assert (raised.value.source, raised.value.error_type) == ("openalex", error_type)
    assert raised.value.retryable


@pytest.mark.unit
def test_a_spent_daily_budget_is_rate_limited_with_a_capped_wait(openalex):
    with pytest.raises(SourceError) as raised:
        run(openalex.search("budget spent"))
    assert raised.value.error_type == "rate_limited"
    assert "daily_budget" in str(raised.value)
    assert raised.value.retry_after.total_seconds() == 60


@pytest.mark.unit
def test_an_emptied_search_answer_is_an_error_not_none_found(openalex):
    with fault_injection(faults({"scenario": "S3", "fault": "empty_result"})):
        with pytest.raises(SourceError) as raised:
            run(openalex.search("Deep learning"))
    assert raised.value.error_type == "bad_response"


@pytest.mark.unit
def test_a_refused_request_is_not_retryable(openalex):
    with pytest.raises(SourceError) as raised:
        run(openalex.search("bad request"))
    assert (raised.value.error_type, raised.value.retryable) == ("bad_request", False)


# --- activities ------------------------------------------------------------------------------


def reference(**fields):
    return ReferenceQuery(reference_id="b2", raw_text=fields.pop("raw_text", "Vaswani A et al. Attention is all you need. 2017"), **fields)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_id_activity_prefers_the_doi_then_the_arxiv_id(openalex):
    by_doi = await ActivityEnvironment().run(openalex_lookup_id, reference(doi="10.1038/nature14539", arxiv_id="1706.03762"))
    by_arxiv = await ActivityEnvironment().run(openalex_lookup_id, reference(arxiv_id="1706.03762"))
    assert (by_doi.query, by_doi.records[0].title) == ("doi:10.1038/nature14539", "Deep learning")
    assert (by_arxiv.query, by_arxiv.records[0].title) == ("arxiv:1706.03762", "Attention Is All You Need")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_id_activity_skips_a_reference_without_identifiers(openalex):
    outcome = await ActivityEnvironment().run(openalex_lookup_id, reference())
    assert (outcome.status, outcome.error) == ("skipped", "no DOI, arXiv ID or PMID")
    assert FakeOpenAlex.requests == []


@pytest.mark.unit
@pytest.mark.asyncio
async def test_search_activity_prefers_the_title(openalex):
    with_title = await ActivityEnvironment().run(openalex_search, reference(title="Attention is all you need"))
    without = await ActivityEnvironment().run(openalex_search, reference())
    assert with_title.query == "search:Attention is all you need"
    assert without.query == "search:Vaswani A et al. Attention is all you need. 2017"
    assert with_title.status == without.status == "answered"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_activity_raises_temporal_errors_with_the_error_type(openalex):
    with fault_injection(faults({"fault": "timeout"})):
        with pytest.raises(ApplicationError) as raised:
            await ActivityEnvironment().run(openalex_search, reference(title="x"))
    assert (raised.value.type, raised.value.non_retryable) == ("timeout", False)

    with pytest.raises(ApplicationError) as raised:
        await ActivityEnvironment().run(openalex_search, reference(title="bad request"))
    assert (raised.value.type, raised.value.non_retryable) == ("bad_request", True)
