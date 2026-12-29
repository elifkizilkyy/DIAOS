"""
arXiv client and its activities (#15).

A local server stands in for the arXiv API (same Atom format), so the tests need no network.
Error cases use the fault injection (#14).
"""

import asyncio
import http.server
import threading
import time
from urllib.parse import parse_qs, urlsplit

import pytest
from temporalio.exceptions import ApplicationError
from temporalio.testing import ActivityEnvironment

from src.activities.lookup_activities import arxiv_lookup_id, arxiv_search
from src.lookup.arxiv import ArxivClient, normalise_arxiv_id
from src.lookup.errors import SourceError
from src.lookup.models import ReferenceQuery
from src.reliability.faults import config_from_dict, fault_injection

FEED_START = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<feed xmlns="http://www.w3.org/2005/Atom" xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/" '
    'xmlns:arxiv="http://arxiv.org/schemas/atom"><title>arXiv Query</title>'
)


def entry(arxiv_id, title, authors, published, doi=None, journal_ref=None):
    extra = (f"<arxiv:doi>{doi}</arxiv:doi>" if doi else "") + (f"<arxiv:journal_ref>{journal_ref}</arxiv:journal_ref>" if journal_ref else "")
    names = "".join(f"<author><name>{name}</name></author>" for name in authors)
    return (
        f"<entry><id>http://arxiv.org/abs/{arxiv_id}</id><published>{published}</published>"
        f"<title>{title}</title><summary>An abstract.</summary>{names}{extra}"
        f'<link href="http://arxiv.org/abs/{arxiv_id}" rel="alternate" type="text/html"/></entry>'
    )


def feed(total, *entries):
    return f"{FEED_START}<opensearch:totalResults>{total}</opensearch:totalResults>{''.join(entries)}</feed>"


ATTENTION = entry("1706.03762v7", "Attention Is All\n      You Need", ["Ashish Vaswani", "Noam Shazeer", "Niki Parmar"], "2017-06-12T17:57:34Z")
BERT = entry("1810.04805v2", "BERT: Pre-training of Deep Bidirectional Transformers", ["Jacob Devlin", "Ming-Wei Chang"], "2018-10-11T00:50:01Z",
             doi="10.18653/v1/N19-1423", journal_ref="NAACL 2019")
OLD_STYLE = entry("hep-th/9901001v1", "An old-style paper", ["A. N. Author"], "1999-01-01T00:00:00Z")
ERROR_ENTRY = (
    "<entry><id>http://arxiv.org/api/errors#incorrect_id_format_for_1234.12345</id>"
    "<title>Error</title><summary>incorrect id format for 1234.12345</summary>"
    "<author><name>arXiv api core</name></author></entry>"
)
OTHER_ERROR = (
    "<entry><id>http://arxiv.org/api/errors#unknown</id><title>Error</title>"
    "<summary>something went wrong</summary><author><name>arXiv api core</name></author></entry>"
)


class FakeArxiv(http.server.BaseHTTPRequestHandler):
    requests: list[dict] = []

    def do_GET(self):
        parts = urlsplit(self.path)
        params = {key: values[0] for key, values in parse_qs(parts.query).items()}
        FakeArxiv.requests.append({"path": parts.path, "params": params, "time": time.monotonic()})
        ids = params.get("id_list")
        query = params.get("search_query", "")
        if ids == "1706.03762":
            body = feed(1, ATTENTION)
        elif ids == "1810.04805":
            body = feed(1, BERT)
        elif ids == "hep-th/9901001":
            body = feed(1, OLD_STYLE)
        elif ids == "1234.12345":
            body = feed(1, ERROR_ENTRY)
        elif ids == "2999.00001":
            body = feed(1, "<entry><id>http://arxiv.org/abs/2999.00001</id><title></title></entry>")
        elif ids:
            body = feed(0)
        elif query.startswith('ti:"Attention is all we need') or query.startswith('ti:"It is all'):
            body = feed(0)
        elif "nothing" in query:
            body = feed(0)
        elif "broken" in query:
            body = feed(1, OTHER_ERROR)
        elif "inconsistent" in query:
            body = feed(17)
        else:
            body = feed(1000, *([ATTENTION, BERT, OLD_STYLE] * 3)[: int(params.get("max_results", 10))])
        data = body.encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/atom+xml; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def arxiv_url():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeArxiv)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


@pytest.fixture
def arxiv(arxiv_url, monkeypatch):
    monkeypatch.setenv("ARXIV_BASE_URL", arxiv_url)
    monkeypatch.setenv("ARXIV_MIN_INTERVAL", "0")
    FakeArxiv.requests.clear()
    return ArxivClient()


def faults(*rules):
    return config_from_dict({"seed": 1, "rules": list(rules)})


def run(coroutine):
    return asyncio.run(coroutine)


# --- ids --------------------------------------------------------------------------------------


@pytest.mark.unit
@pytest.mark.parametrize(
    "written, expected",
    [
        ("1706.03762", "1706.03762"),
        ("arXiv:1706.03762v5", "1706.03762"),
        ("https://arxiv.org/abs/1706.03762v7", "1706.03762"),
        ("http://arxiv.org/pdf/1706.03762.pdf", "1706.03762"),
        ("10.48550/arXiv.1706.03762", "1706.03762"),
        ("hep-th/9901001v2", "hep-th/9901001"),
        ("", None),
    ],
)
def test_arxiv_ids_are_normalised(written, expected):
    assert normalise_arxiv_id(written) == expected


# --- answers ---------------------------------------------------------------------------------


@pytest.mark.unit
def test_lookup_returns_the_record_in_the_common_format(arxiv):
    [record] = run(arxiv.lookup("arXiv:1706.03762v5"))

    assert (record.source, record.source_id, record.arxiv_id) == ("arxiv", "1706.03762", "1706.03762")
    assert record.title == "Attention Is All You Need"
    assert record.authors == ["Vaswani", "Shazeer", "Parmar"]
    assert (record.year, record.doi, record.venue) == (2017, None, None)
    assert record.url == "https://arxiv.org/abs/1706.03762"
    assert "<title>Attention Is All" in record.raw["atom"]
    assert FakeArxiv.requests[-1]["params"]["id_list"] == "1706.03762"


@pytest.mark.unit
def test_a_published_version_brings_its_doi_and_venue(arxiv):
    [record] = run(arxiv.lookup("1810.04805"))
    assert (record.doi, record.venue, record.year) == ("10.18653/v1/n19-1423", "NAACL 2019", 2018)


@pytest.mark.unit
def test_old_style_ids_work(arxiv):
    [record] = run(arxiv.lookup("hep-th/9901001"))
    assert (record.arxiv_id, record.authors) == ("hep-th/9901001", ["Author"])


@pytest.mark.unit
def test_an_unknown_id_is_an_answer_with_no_records(arxiv):
    assert run(arxiv.lookup("2401.99999")) == []
    assert run(arxiv.lookup("2999.00001")) == []  # an empty entry instead of an empty feed


@pytest.mark.unit
def test_search_asks_for_the_title_as_a_phrase_and_five_results(arxiv):
    """Not every word with AND: arXiv drops "is", "all", "you", and such a query finds nothing."""
    records = run(arxiv.search("Attention is all you need!"))

    assert len(records) == 5
    assert len(FakeArxiv.requests) == 1
    sent = FakeArxiv.requests[-1]["params"]
    assert (sent["search_query"], sent["max_results"]) == ('ti:"Attention is all you need"', "5")


@pytest.mark.unit
def test_a_title_worded_differently_is_searched_again_by_its_meaningful_words(arxiv):
    """The phrase finds nothing when a word differs; the meaningful words still match.
    (A misspelled word would not: arXiv matches whole words. Crossref and OpenAlex search fuzzily.)"""
    records = run(arxiv.search("Attention is all we need"))

    assert [request["params"]["search_query"] for request in FakeArxiv.requests] == [
        'ti:"Attention is all we need"',
        "ti:Attention AND ti:need",
    ]
    assert records[0].title == "Attention Is All You Need"


@pytest.mark.unit
def test_a_title_without_meaningful_words_is_not_searched_twice(arxiv):
    assert run(arxiv.search("It is all")) == []
    assert [request["params"]["search_query"] for request in FakeArxiv.requests] == ['ti:"It is all"']


@pytest.mark.unit
def test_a_search_with_no_results_is_an_answer_with_no_records(arxiv):
    assert run(arxiv.search("nothing at all")) == []


@pytest.mark.unit
def test_requests_are_spaced_by_the_minimum_interval(arxiv_url):
    client = ArxivClient(base_url=arxiv_url, min_interval=0.3)
    FakeArxiv.requests.clear()

    async def both():
        await asyncio.gather(client.lookup("1706.03762"), client.lookup("1810.04805"))

    run(both())
    first, second = sorted(request["time"] for request in FakeArxiv.requests)
    assert second - first >= 0.28


# --- failures ---------------------------------------------------------------------------------


@pytest.mark.unit
def test_a_malformed_id_is_refused_before_asking(arxiv):
    with pytest.raises(SourceError) as raised:
        run(arxiv.lookup("not-an-id"))
    assert raised.value.error_type == "bad_request"
    assert FakeArxiv.requests == []


@pytest.mark.unit
def test_an_error_entry_from_arxiv_is_an_error_never_a_paper(arxiv):
    with pytest.raises(SourceError) as raised:
        run(arxiv.lookup("1234.12345"))
    assert (raised.value.error_type, raised.value.retryable) == ("bad_request", False)
    assert "incorrect id format" in str(raised.value)

    with pytest.raises(SourceError) as raised:
        run(arxiv.search("broken"))
    assert (raised.value.error_type, raised.value.retryable) == ("bad_response", True)


@pytest.mark.unit
def test_a_search_that_reports_results_but_holds_none_is_an_error(arxiv):
    with pytest.raises(SourceError) as raised:
        run(arxiv.search("inconsistent"))
    assert raised.value.error_type == "bad_response"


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
def test_each_fault_becomes_a_retryable_error_of_its_type(arxiv, fault, error_type):
    with fault_injection(faults({"scenario": "S2", "fault": fault})):
        with pytest.raises(SourceError) as raised:
            run(arxiv.lookup("1706.03762"))
    assert (raised.value.source, raised.value.error_type) == ("arxiv", error_type)
    assert raised.value.retryable


@pytest.mark.unit
def test_known_limit_an_emptied_arxiv_answer_looks_like_none_found(arxiv):
    """
    S3: the fault removes every entry and sets the count to 0, which is exactly what a real
    "no such paper" looks like. The client cannot tell them apart; asking other sources (#16) can.
    """
    with fault_injection(faults({"scenario": "S3", "fault": "empty_result"})):
        assert run(arxiv.search("Attention is all you need")) == []


# --- activities ------------------------------------------------------------------------------


def reference(**fields):
    return ReferenceQuery(reference_id="b3", raw_text="Vaswani et al. 2017", **fields)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_id_activity_takes_the_id_from_arxivs_doi_too(arxiv):
    by_doi = await ActivityEnvironment().run(arxiv_lookup_id, reference(doi="10.48550/arXiv.1706.03762"))
    assert (by_doi.status, by_doi.query, by_doi.records[0].title) == ("answered", "id:1706.03762", "Attention Is All You Need")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_activities_skip_what_arxiv_cannot_be_asked(arxiv):
    no_id = await ActivityEnvironment().run(arxiv_lookup_id, reference(doi="10.1038/nature14539"))
    no_title = await ActivityEnvironment().run(arxiv_search, reference())
    assert (no_id.status, no_id.error) == ("skipped", "no arXiv ID")
    assert (no_title.status, no_title.error) == ("skipped", "no title")
    assert FakeArxiv.requests == []


@pytest.mark.unit
@pytest.mark.asyncio
async def test_activity_raises_temporal_errors_with_the_error_type(arxiv):
    with fault_injection(faults({"fault": "http_503"})):
        with pytest.raises(ApplicationError) as raised:
            await ActivityEnvironment().run(arxiv_search, reference(title="Attention"))
    assert (raised.value.type, raised.value.non_retryable) == ("server_error", False)

    with pytest.raises(ApplicationError) as raised:
        await ActivityEnvironment().run(arxiv_lookup_id, reference(arxiv_id="1234.12345"))
    assert (raised.value.type, raised.value.non_retryable) == ("bad_request", True)
