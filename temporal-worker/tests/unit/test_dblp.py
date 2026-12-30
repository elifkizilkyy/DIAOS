"""
DBLP client and its activity (#15).

A local server stands in for DBLP's search API (same JSON format), so the tests need no network.
Error cases use the fault injection (#14).
"""

import asyncio
import http.server
import json
import threading
from urllib.parse import parse_qs, urlsplit

import pytest
from temporalio.exceptions import ApplicationError
from temporalio.testing import ActivityEnvironment

from src.activities.lookup_activities import dblp_search
from src.lookup.dblp import DblpClient
from src.lookup.errors import SourceError
from src.lookup.models import ReferenceQuery
from src.reliability.faults import config_from_dict, fault_injection


def hit(key, title, authors, year, venue, doi=None):
    info = {
        "authors": {"author": authors},
        "title": title,
        "venue": venue,
        "year": year,
        "type": "Conference and Workshop Papers",
        "key": key,
        "url": f"https://dblp.org/rec/{key}",
    }
    if doi:
        info["doi"] = doi
    return {"@score": "9", "@id": "1", "info": info, "url": "URL#1"}


ATTENTION = hit("conf/nips/VaswaniSPUJGKP17", "Attention is All you Need.",
                [{"@pid": "1", "text": "Ashish Vaswani"}, {"@pid": "2", "text": "Noam Shazeer"}], "2017", "NIPS")
SINGLE_AUTHOR = hit("journals/x/Doe20", "A paper by one person.", {"@pid": "3", "text": "Wei Wang 0001"}, "2020", ["J. Example", "Special Issue"])
CORR = hit("journals/corr/VaswaniSPUJGKP17", "Attention Is All You Need.",
           [{"@pid": "1", "text": "Ashish Vaswani"}], "2017", "CoRR", doi="10.48550/ARXIV.1706.03762")


def answer(total, hits):
    found = {"@total": str(total), "@computed": str(total), "@sent": str(len(hits)), "@first": "0"}
    if hits:
        found["hit"] = hits
    return {"result": {"query": "q", "status": {"@code": "200", "text": "OK"}, "hits": found}}


class FakeDblp(http.server.BaseHTTPRequestHandler):
    requests: list[dict] = []

    def do_GET(self):
        parts = urlsplit(self.path)
        params = {key: values[0] for key, values in parse_qs(parts.query).items()}
        FakeDblp.requests.append({"path": parts.path, "params": params})
        query = params.get("q", "")
        status = 200
        if parts.path != "/search/publ/api":
            status, body = 404, {"error": "not found"}
        elif "bot wall" in query:
            page = '<!doctype html><html><head><title>Making sure you&#39;re not a bot!</title><link rel="stylesheet" href="/.within.website/x/xess/xess.min.css"></head></html>'
            data = page.encode()
            self.send_response(202)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        elif "bad request" in query:
            status, body = 400, {"error": "bad query"}
        elif "nothing" in query:
            body = answer(0, [])
        elif "one person" in query:
            body = answer(1, SINGLE_AUTHOR)  # a single hit is an object, not a list
        else:
            body = answer(1234, ([ATTENTION, SINGLE_AUTHOR, CORR] * 3)[: int(params.get("h", 30))])
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def dblp_url():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeDblp)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


@pytest.fixture
def dblp(dblp_url, monkeypatch):
    monkeypatch.setenv("DBLP_BASE_URL", dblp_url)
    monkeypatch.setenv("DBLP_MIN_INTERVAL", "0")
    FakeDblp.requests.clear()
    return DblpClient()


def faults(*rules):
    return config_from_dict({"seed": 1, "rules": list(rules)})


def run(coroutine):
    return asyncio.run(coroutine)


# --- answers ---------------------------------------------------------------------------------


@pytest.mark.unit
def test_search_returns_records_in_the_common_format(dblp):
    records = run(dblp.search("Attention is all you need"))

    assert len(records) == 5
    first = records[0]
    assert (first.source, first.source_id) == ("dblp", "conf/nips/VaswaniSPUJGKP17")
    assert first.title == "Attention is All you Need"
    assert first.authors == ["Vaswani", "Shazeer"]
    assert (first.year, first.venue, first.doi) == (2017, "NIPS", None)
    assert first.url == "https://dblp.org/rec/conf/nips/VaswaniSPUJGKP17"
    assert first.raw == ATTENTION
    sent = FakeDblp.requests[-1]["params"]
    assert (sent["q"], sent["format"], sent["h"]) == ("Attention is all you need", "json", "5")


@pytest.mark.unit
def test_one_author_one_hit_homonym_numbers_and_venue_lists_are_handled(dblp):
    [record] = run(dblp.search("A paper by one person"))
    assert record.authors == ["Wang"]
    assert record.venue == "J. Example, Special Issue"


@pytest.mark.unit
def test_an_arxiv_entry_brings_its_arxiv_id(dblp):
    corr = run(dblp.search("Attention"))[2]
    assert (corr.doi, corr.arxiv_id, corr.venue) == ("10.48550/arxiv.1706.03762", "1706.03762", "CoRR")


@pytest.mark.unit
def test_a_search_with_no_hits_is_an_answer_with_no_records(dblp):
    assert run(dblp.search("nothing like this")) == []


@pytest.mark.unit
def test_punctuation_is_removed_from_the_query(dblp):
    run(dblp.search('"BERT": pre-training (of) deep transformers!'))
    assert FakeDblp.requests[-1]["params"]["q"] == "BERT : pre-training of deep transformers"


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
def test_each_fault_becomes_a_retryable_error_of_its_type(dblp, fault, error_type):
    with fault_injection(faults({"scenario": "S2", "fault": fault})):
        with pytest.raises(SourceError) as raised:
            run(dblp.search("Attention"))
    assert (raised.value.source, raised.value.error_type) == ("dblp", error_type)
    assert raised.value.retryable


@pytest.mark.unit
def test_an_emptied_answer_is_an_error_not_none_found(dblp):
    with fault_injection(faults({"scenario": "S3", "fault": "empty_result"})):
        with pytest.raises(SourceError) as raised:
            run(dblp.search("Attention"))
    assert raised.value.error_type == "bad_response"


@pytest.mark.unit
def test_a_bot_protection_page_is_blocked_and_not_retried(dblp):
    """Seen live in December 2026: every DBLP address answers HTTP 202 with an Anubis page."""
    with pytest.raises(SourceError) as raised:
        run(dblp.search("bot wall"))
    assert (raised.value.error_type, raised.value.retryable) == ("blocked", False)
    assert "bot protection" in str(raised.value)


@pytest.mark.unit
def test_a_refused_request_is_not_retryable(dblp):
    with pytest.raises(SourceError) as raised:
        run(dblp.search("bad request"))
    assert (raised.value.error_type, raised.value.retryable) == ("bad_request", False)


# --- activity --------------------------------------------------------------------------------


def reference(**fields):
    return ReferenceQuery(reference_id="b4", raw_text="Vaswani et al. 2017", **fields)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_activity_searches_by_title(dblp):
    outcome = await ActivityEnvironment().run(dblp_search, reference(title="Attention is all you need"))
    assert (outcome.source, outcome.status, outcome.query) == ("dblp", "answered", "title:Attention is all you need")
    assert outcome.records[0].source_id == "conf/nips/VaswaniSPUJGKP17"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_activity_skips_a_reference_without_a_title(dblp):
    outcome = await ActivityEnvironment().run(dblp_search, reference())
    assert (outcome.status, outcome.error) == ("skipped", "no title")
    assert FakeDblp.requests == []


@pytest.mark.unit
@pytest.mark.asyncio
async def test_activity_raises_temporal_errors_with_the_error_type(dblp):
    with fault_injection(faults({"fault": "http_503"})):
        with pytest.raises(ApplicationError) as raised:
            await ActivityEnvironment().run(dblp_search, reference(title="Attention"))
    assert (raised.value.type, raised.value.non_retryable) == ("server_error", False)

    with pytest.raises(ApplicationError) as raised:
        await ActivityEnvironment().run(dblp_search, reference(title="bot wall"))
    assert (raised.value.type, raised.value.non_retryable) == ("blocked", True)
