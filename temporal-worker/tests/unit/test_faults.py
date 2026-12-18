"""
Fault injection for external HTTP calls (issue #14, REQ-M-07).

A local HTTP server stands in for the external services, so these tests need no network. Its
answers carry a call counter, so a test can tell whether a request reached it.
"""

import asyncio
import http.server
import json
import threading

import httpx
import pytest
import requests

from src.reliability.faults import (
    PLACEHOLDER_PDF,
    FaultConfigError,
    config_from_dict,
    fault_injection,
    load_config,
)

ATOM = (
    b'<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">'
    b"<opensearch:totalResults>2</opensearch:totalResults>"
    b"<entry><title>A</title></entry>\n<entry><title>B</title></entry></feed>"
)
LLM_CONTENT = json.dumps({"action": "use_tool", "tool_name": "search", "tool_args": {"query": "attention"}})


class Service(http.server.BaseHTTPRequestHandler):
    calls = 0

    def _answer(self):
        Service.calls += 1
        if self.path.startswith("/atom"):
            body, content_type = ATOM, "application/atom+xml"
        elif self.path.startswith("/chat"):
            completion = {"choices": [{"message": {"role": "assistant", "content": LLM_CONTENT}}]}
            body, content_type = json.dumps(completion).encode(), "application/json"
        elif self.path.startswith("/paper.pdf"):
            body, content_type = b"%PDF-1.7 real paper content " * 20, "application/pdf"
        else:
            body = json.dumps({"path": self.path, "call": Service.calls, "results": [1, 2, 3]}).encode()
            content_type = "application/json"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = _answer
    do_POST = _answer

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def service():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Service)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def faults(*rules, seed=0):
    return config_from_dict({"seed": seed, "rules": list(rules)})


async def get_async(url):
    async with httpx.AsyncClient() as client:
        return await client.get(url)


@pytest.mark.unit
def test_without_configuration_nothing_is_patched(service, monkeypatch):
    monkeypatch.delenv("DIAOS_FAULTS", raising=False)
    original = requests.Session.send
    with fault_injection() as injector:
        assert injector is None
        assert requests.Session.send is original
        assert requests.get(f"{service}/a").status_code == 200


@pytest.mark.unit
@pytest.mark.parametrize("fault, status", [("http_500", 500), ("http_502", 502), ("http_503", 503), ("http_429", 429)])
def test_an_error_fault_answers_without_calling_the_service(service, fault, status):
    calls_before = Service.calls
    with fault_injection(faults({"fault": fault, "scenario": "S2"})):
        sync_response = requests.get(f"{service}/a")
        httpx_response = httpx.get(f"{service}/a")
        async_response = asyncio.run(get_async(f"{service}/a"))

    assert [sync_response.status_code, httpx_response.status_code, async_response.status_code] == [status] * 3
    assert Service.calls == calls_before
    if fault == "http_429":
        assert sync_response.headers["Retry-After"] == httpx_response.headers["Retry-After"] == "1"


@pytest.mark.unit
def test_an_error_fault_reaches_raise_for_status(service):
    with fault_injection(faults({"fault": "http_503"})):
        with pytest.raises(requests.HTTPError):
            requests.get(f"{service}/a").raise_for_status()
        with pytest.raises(httpx.HTTPStatusError):
            httpx.get(f"{service}/a").raise_for_status()


@pytest.mark.unit
def test_timeouts_and_connection_errors_raise_the_client_s_own_exceptions(service):
    with fault_injection(faults({"fault": "timeout"})):
        with pytest.raises(requests.exceptions.Timeout):
            requests.get(f"{service}/a")
        with pytest.raises(httpx.TimeoutException):
            httpx.get(f"{service}/a")
        with pytest.raises(httpx.TimeoutException):
            asyncio.run(get_async(f"{service}/a"))

    with fault_injection(faults({"fault": "connection_error"})):
        with pytest.raises(requests.exceptions.ConnectionError):
            requests.get(f"{service}/a")
        with pytest.raises(httpx.ConnectError):
            httpx.get(f"{service}/a")


@pytest.mark.unit
def test_only_matching_hosts_and_paths_get_the_fault(service):
    with fault_injection(faults({"fault": "http_503", "hosts": ["api.openalex.org"]})):
        assert requests.get(f"{service}/a").status_code == 200
    with fault_injection(faults({"fault": "http_503", "hosts": ["127.0.0.*"], "path": "/broken*"})):
        assert requests.get(f"{service}/fine").status_code == 200
        assert requests.get(f"{service}/broken/1").status_code == 503


@pytest.mark.unit
def test_the_same_seed_hits_the_same_requests_and_another_seed_different_ones(service):
    urls = [f"{service}/item/{n}" for n in range(40)]

    def hit(seed):
        with fault_injection(faults({"fault": "http_503", "rate": 0.5}, seed=seed)):
            return [requests.get(url).status_code == 503 for url in urls]

    first, second, other_seed = hit(1), hit(1), hit(2)
    assert first == second
    assert first != other_seed
    assert 10 < sum(first) < 30


@pytest.mark.unit
def test_the_choice_does_not_depend_on_the_order_of_requests(service):
    urls = [f"{service}/item/{n}" for n in range(20)]

    def hit(order):
        with fault_injection(faults({"fault": "http_503", "rate": 0.5}, seed=3)):
            return {url: requests.get(url).status_code == 503 for url in order}

    assert hit(urls) == hit(list(reversed(urls)))


@pytest.mark.unit
def test_after_and_max_limit_when_faults_are_injected(service):
    with fault_injection(faults({"fault": "http_503", "after": 2, "max": 1})) as injector:
        statuses = [requests.get(f"{service}/a").status_code for _ in range(5)]
    assert statuses == [200, 200, 503, 200, 200]
    assert len(injector.injected) == 1


@pytest.mark.unit
def test_empty_result_empties_json_lists_and_atom_entries(service):
    with fault_injection(faults({"fault": "empty_result", "scenario": "S3"})):
        assert requests.get(f"{service}/search").json()["results"] == []
        assert httpx.get(f"{service}/search").json()["results"] == []
        atom = requests.get(f"{service}/atom").content
    assert b"<entry" not in atom
    assert b"<opensearch:totalResults>0</opensearch:totalResults>" in atom


@pytest.mark.unit
def test_truncated_body_keeps_only_part_of_the_body(service):
    full = requests.get(f"{service}/paper.pdf").content
    with fault_injection(faults({"fault": "truncated_body", "fraction": 0.25})):
        truncated = requests.get(f"{service}/paper.pdf").content
        truncated_httpx = asyncio.run(get_async(f"{service}/paper.pdf")).content
    assert truncated == truncated_httpx == full[: len(full) // 4]


@pytest.mark.unit
def test_llm_faults_break_only_the_message_content(service):
    with fault_injection(faults({"fault": "llm_truncated_json", "scenario": "S4"})):
        completion = httpx.post(f"{service}/chat", json={"model": "x"}).json()
    content = completion["choices"][0]["message"]["content"]
    assert content == LLM_CONTENT[: len(LLM_CONTENT) // 2]
    with pytest.raises(ValueError):
        json.loads(content)

    with fault_injection(faults({"fault": "llm_wrong_schema", "scenario": "S4"})):
        completion = httpx.post(f"{service}/chat", json={"model": "x"}).json()
    assert json.loads(completion["choices"][0]["message"]["content"]) == {"unexpected": "shape"}


@pytest.mark.unit
def test_placeholder_pdf_replaces_the_paper(service):
    with fault_injection(faults({"fault": "placeholder_pdf", "scenario": "S6", "path": "*.pdf"})):
        assert requests.get(f"{service}/paper.pdf").content == PLACEHOLDER_PDF
        assert requests.get(f"{service}/a").json()["results"] == [1, 2, 3]


@pytest.mark.unit
def test_every_injected_fault_is_logged(service, tmp_path):
    log = tmp_path / "faults.jsonl"
    with fault_injection(faults({"fault": "http_503", "scenario": "S7", "path": "/down*"}), log_path=str(log)) as injector:
        requests.get(f"{service}/down/1")
        requests.get(f"{service}/up")
        httpx.get(f"{service}/down/2")

    entries = [json.loads(line) for line in log.read_text().splitlines()]
    assert [(e["scenario"], e["fault"], e["url"]) for e in entries] == [
        ("S7", "http_503", f"{service}/down/1"),
        ("S7", "http_503", f"{service}/down/2"),
    ]
    assert injector.injected == entries


@pytest.mark.unit
def test_patches_are_removed_afterwards(service):
    original_requests, original_httpx = requests.Session.send, httpx.Client.send
    with fault_injection(faults({"fault": "http_503"})):
        assert requests.Session.send is not original_requests
    assert requests.Session.send is original_requests
    assert httpx.Client.send is original_httpx
    assert requests.get(f"{service}/a").status_code == 200


@pytest.mark.unit
def test_configuration_from_inline_json_yaml_file_and_environment(service, tmp_path, monkeypatch):
    assert load_config('{"rules": [{"fault": "timeout"}]}').rules[0].fault == "timeout"

    path = tmp_path / "faults.yaml"
    path.write_text("seed: 4\nrules:\n  - fault: http_429\n    scenario: S2\n    rate: 0.2\n")
    config = load_config(str(path))
    assert (config.seed, config.rules[0].fault, config.rules[0].rate) == (4, "http_429", 0.2)

    monkeypatch.setenv("DIAOS_FAULTS", '{"rules": [{"fault": "http_503"}]}')
    with fault_injection():
        assert requests.get(f"{service}/a").status_code == 503


@pytest.mark.unit
@pytest.mark.parametrize(
    "data",
    [
        {"rules": [{"fault": "meteor_strike"}]},
        {"rules": [{"fault": "http_503", "rate": 1.5}]},
        {"rules": [{"fault": "truncated_body", "fraction": 1}]},
        {"rules": [{"fault": "http_503", "probability": 0.5}]},
        {"no_rules": []},
    ],
)
def test_invalid_configurations_are_rejected(data):
    with pytest.raises(FaultConfigError):
        config_from_dict(data)


@pytest.mark.unit
def test_a_missing_configuration_file_is_rejected(tmp_path):
    with pytest.raises(FaultConfigError):
        load_config(str(tmp_path / "missing.yaml"))


@pytest.mark.unit
def test_faults_work_in_replay_and_are_never_recorded(service, tmp_path):
    from src.reliability.recording import http_recording

    recording = tmp_path / "run.yaml"
    with http_recording("record", str(recording)), fault_injection(faults({"fault": "http_503", "path": "/b"})):
        recorded_a = requests.get(f"{service}/a").json()
        assert requests.get(f"{service}/b").status_code == 503
    assert "/b" not in recording.read_text()
    assert "injected" not in recording.read_text()

    calls_before = Service.calls
    with http_recording("replay", str(recording)), fault_injection(faults({"fault": "empty_result", "path": "/a"})):
        assert requests.get(f"{service}/a").json() == {**recorded_a, "results": []}
    with http_recording("replay", str(recording)):
        assert requests.get(f"{service}/a").json() == recorded_a
    assert Service.calls == calls_before


@pytest.mark.unit
def test_the_scenario_configurations_in_the_repository_are_valid():
    from pathlib import Path

    files = sorted((Path(__file__).parents[2] / "faults").glob("S*.yaml"))
    assert files
    for path in files:
        config = load_config(str(path))
        assert all(rule.scenario == path.name.split("-")[0] for rule in config.rules), path.name


@pytest.mark.unit
def test_crash_worker_kills_and_restarts_the_command(tmp_path):
    import subprocess
    import sys
    from pathlib import Path

    starts = tmp_path / "starts.txt"
    log = tmp_path / "faults.jsonl"
    # Records each start, then runs until killed; the third start (after two crashes) ends by itself.
    worker = (
        "import pathlib, sys, time; p = pathlib.Path(sys.argv[1]); "
        "n = len(p.read_text().splitlines()) + 1 if p.exists() else 1; "
        "p.write_text(p.read_text() + 'start\\n' if p.exists() else 'start\\n'); "
        "time.sleep(0.1 if n == 3 else 60)"
    )
    script = Path(__file__).parents[2] / "scripts" / "crash_worker.py"
    result = subprocess.run(
        [sys.executable, str(script), "--after", "1", "--times", "2", "--restart-delay", "0", "--log", str(log),
         "--", sys.executable, "-c", worker, str(starts)],
        capture_output=True, text=True, timeout=30,
    )

    assert result.returncode == 0, result.stderr
    assert starts.read_text().splitlines() == ["start"] * 3
    entries = [json.loads(line) for line in log.read_text().splitlines()]
    assert [(e["scenario"], e["fault"], e["crash"]) for e in entries] == [("S1", "worker_crash", 1), ("S1", "worker_crash", 2)]
