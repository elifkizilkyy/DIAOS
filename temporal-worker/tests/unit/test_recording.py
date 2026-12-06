"""
Record and replay of external HTTP calls (issue #13, REQ-M-03).

A local HTTP server stands in for the external APIs, so these tests need no network. It answers
every request with a new counter value, like a live service whose answers change over time: a
replay that gives the recorded value back proves no request reached the server.
"""

import asyncio
import http.server
import json
import threading

import httpx
import pytest
import requests
import yaml

from src import recording
from src.recording import RecordingError, http_recording, misses, misses_path


class ChangingService(http.server.BaseHTTPRequestHandler):
    """Answers each request with an increasing counter, so live answers never repeat."""

    calls = 0

    def do_GET(self):
        ChangingService.calls += 1
        body = json.dumps({"path": self.path, "call": ChangingService.calls}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        self.do_GET()

    def log_message(self, *args):
        pass


@pytest.fixture
def service():
    server = http.server.HTTPServer(("127.0.0.1", 0), ChangingService)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


@pytest.fixture(autouse=True)
def no_mode_from_environment(monkeypatch):
    monkeypatch.delenv(recording.MODE_ENV, raising=False)
    monkeypatch.delenv(recording.RECORDING_ENV, raising=False)


def get_with_requests(url):
    return requests.get(url, timeout=5).json()


async def get_with_httpx(url):
    # The OpenAI SDK uses httpx, so the LLM calls go through this path.
    async with httpx.AsyncClient() as client:
        return (await client.get(url)).json()


@pytest.mark.unit
def test_replay_returns_the_recorded_answers_without_calling_the_service(service, tmp_path):
    recording_file = tmp_path / "run.yaml"

    with http_recording("record", str(recording_file)):
        recorded_sync = get_with_requests(f"{service}/search?q=attention")
        recorded_async = asyncio.run(get_with_httpx(f"{service}/works/1"))

    calls_after_recording = ChangingService.calls

    with http_recording("replay", str(recording_file)):
        assert get_with_requests(f"{service}/search?q=attention") == recorded_sync
        assert asyncio.run(get_with_httpx(f"{service}/works/1")) == recorded_async

    assert ChangingService.calls == calls_after_recording
    assert misses() == []


@pytest.mark.unit
def test_two_replays_of_the_same_input_give_identical_results(service, tmp_path):
    recording_file = tmp_path / "run.yaml"
    urls = [f"{service}/search?q=attention", f"{service}/search?q=transformer", f"{service}/works/7"]

    with http_recording("record", str(recording_file)):
        for url in urls:
            get_with_requests(url)

    results = []
    for _ in range(2):
        with http_recording("replay", str(recording_file)):
            results.append([get_with_requests(url) for url in urls])

    assert results[0] == results[1]


@pytest.mark.unit
def test_a_retried_request_replays_the_same_answer(service, tmp_path):
    recording_file = tmp_path / "run.yaml"

    with http_recording("record", str(recording_file)):
        recorded = get_with_requests(f"{service}/search?q=attention")

    with http_recording("replay", str(recording_file)):
        assert get_with_requests(f"{service}/search?q=attention") == recorded
        assert get_with_requests(f"{service}/search?q=attention") == recorded


@pytest.mark.unit
def test_a_request_without_recording_fails_loudly_and_is_logged(service, tmp_path):
    recording_file = tmp_path / "run.yaml"

    with http_recording("record", str(recording_file)):
        get_with_requests(f"{service}/search?q=attention")

    with http_recording("replay", str(recording_file)):
        with pytest.raises(Exception, match="(?i)cassette|overwrite"):
            get_with_requests(f"{service}/search?q=never-recorded")

    assert [miss["uri"] for miss in misses()] == [f"{service}/search?q=never-recorded"]
    logged = [json.loads(line) for line in misses_path(recording_file).read_text().splitlines()]
    assert [miss["uri"] for miss in logged] == [f"{service}/search?q=never-recorded"]


@pytest.mark.unit
def test_a_swallowed_miss_still_shows_in_the_misses_file(service, tmp_path):
    """The baseline code catches every exception in its tools (#8); the miss must stay visible."""
    recording_file = tmp_path / "run.yaml"
    with http_recording("record", str(recording_file)):
        get_with_requests(f"{service}/search?q=attention")

    def tool_that_swallows_errors():
        try:
            return get_with_requests(f"{service}/search?q=never-recorded")
        except Exception as error:
            return {"success": False, "error": str(error)}

    with http_recording("replay", str(recording_file)):
        result = tool_that_swallows_errors()

    assert result["success"] is False
    assert misses_path(recording_file).exists()
    assert len(misses()) == 1


@pytest.mark.unit
def test_a_new_replay_starts_with_an_empty_misses_file(service, tmp_path):
    recording_file = tmp_path / "run.yaml"
    with http_recording("record", str(recording_file)):
        get_with_requests(f"{service}/a")

    with http_recording("replay", str(recording_file)):
        with pytest.raises(Exception):
            get_with_requests(f"{service}/missing")

    with http_recording("replay", str(recording_file)):
        get_with_requests(f"{service}/a")

    assert misses() == []
    assert not misses_path(recording_file).exists()


@pytest.mark.unit
def test_record_mode_extends_an_existing_recording(service, tmp_path):
    recording_file = tmp_path / "run.yaml"

    with http_recording("record", str(recording_file)):
        first = get_with_requests(f"{service}/a")
    with http_recording("record", str(recording_file)):
        assert get_with_requests(f"{service}/a") == first
        second = get_with_requests(f"{service}/b")

    with http_recording("replay", str(recording_file)):
        assert get_with_requests(f"{service}/a") == first
        assert get_with_requests(f"{service}/b") == second


@pytest.mark.unit
def test_api_keys_are_not_written_to_the_recording(service, tmp_path):
    recording_file = tmp_path / "run.yaml"

    with http_recording("record", str(recording_file)):
        requests.get(
            f"{service}/works?api_key=secret-in-query",
            headers={"Authorization": "Bearer secret-in-header"},
            timeout=5,
        )

    # The fake service echoes the URL in its answer, so check the recorded requests.
    recorded_requests = [interaction["request"] for interaction in yaml.safe_load(recording_file.read_text())["interactions"]]
    assert "secret-in-query" not in json.dumps(recorded_requests)
    assert "secret-in-header" not in json.dumps(recorded_requests)


@pytest.mark.unit
def test_live_mode_calls_the_service(service):
    with http_recording("live") as cassette:
        first = get_with_requests(f"{service}/a")
        second = get_with_requests(f"{service}/a")

    assert cassette is None
    assert first != second


@pytest.mark.unit
def test_mode_and_recording_come_from_the_environment(service, tmp_path, monkeypatch):
    recording_file = tmp_path / "run.yaml"
    monkeypatch.setenv(recording.MODE_ENV, "record")
    monkeypatch.setenv(recording.RECORDING_ENV, str(recording_file))
    with http_recording():
        recorded = get_with_requests(f"{service}/a")

    monkeypatch.setenv(recording.MODE_ENV, "replay")
    with http_recording():
        assert get_with_requests(f"{service}/a") == recorded


@pytest.mark.unit
def test_live_is_the_default_mode():
    assert recording.current_mode() == "live"
    assert recording.uses_live_network()


@pytest.mark.unit
def test_an_unknown_mode_is_rejected(monkeypatch):
    monkeypatch.setenv(recording.MODE_ENV, "replay-ish")
    with pytest.raises(RecordingError):
        recording.current_mode()


@pytest.mark.unit
def test_record_and_replay_need_a_recording_file():
    with pytest.raises(RecordingError):
        with http_recording("record"):
            pass


@pytest.mark.unit
def test_replay_of_a_missing_recording_file_is_rejected(tmp_path):
    with pytest.raises(RecordingError, match="does not exist"):
        with http_recording("replay", str(tmp_path / "missing.yaml")):
            pass


@pytest.mark.unit
@pytest.mark.asyncio
async def test_arxiv_mcp_server_is_not_started_outside_live_mode(monkeypatch):
    """The MCP server's own network calls cannot be recorded, so it must not run (#13)."""
    from src.tools import arxiv_client_mcp

    def must_not_start(*args, **kwargs):
        raise AssertionError("arxiv-mcp-server was started in replay mode")

    monkeypatch.setenv(recording.MODE_ENV, "replay")
    monkeypatch.setattr(arxiv_client_mcp, "_mcp_client", None)
    monkeypatch.setattr(arxiv_client_mcp, "ArxivMCPServerClient", must_not_start)

    assert await arxiv_client_mcp.ensure_mcp_server_available() is False
    with pytest.raises(RuntimeError, match="record or replay"):
        await arxiv_client_mcp.get_mcp_client()
