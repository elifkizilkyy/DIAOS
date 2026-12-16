"""
Fault injection for external HTTP calls (issue #14, REQ-M-07).

The baseline and every fix are measured under the same faults. This module injects them at the
HTTP client level (`requests.Session.send`, `httpx.Client.send`, `httpx.AsyncClient.send`), so
the code under test is not changed, and it sits above the record-and-replay layer (#13): the same
fault configuration works in live, record and replay mode. Faults are never written to a
recording, because they are injected before the request reaches vcrpy and after the response
comes back from it.

Configuration comes from the environment:

    DIAOS_FAULTS      a JSON or YAML file, or inline JSON. Not set: no faults.
    DIAOS_FAULT_LOG   JSONL file every injected fault is appended to (optional; the config's
                      "log" field is used otherwise). Every fault is also logged as a warning.

    {
      "seed": 1,
      "log": "~/diaos-runs/faults.jsonl",
      "rules": [
        {"scenario": "S2", "fault": "http_503", "hosts": ["api.openalex.org"], "rate": 0.3},
        {"scenario": "S4", "fault": "llm_truncated_json", "hosts": ["api.openai.com"], "rate": 1, "max": 1}
      ]
    }

Rule fields:
- fault:    what happens, see FAULTS.
- scenario: the failure scenario it stands for (S1-S9), only used for the log.
- hosts:    host patterns (fnmatch, e.g. "*.openalex.org"); default all hosts.
- path:     path pattern (fnmatch), default all paths.
- rate:     share of matching requests that get the fault, 0..1 (default 1).
- after:    let the first `after` matching requests through untouched (default 0).
- max:      stop after this many injected faults (default unlimited).
- fraction: for `truncated_body`, the share of the body that is kept (default 0.5).

Which requests are hit is decided by a hash of the seed, the rule and the request (method, URL,
body, and how often the same request was seen before). Two runs with the same seed and the same
requests get exactly the same faults, also when requests run concurrently. A different seed
picks a different set.

Worker crashes (S1) are not HTTP faults; see scripts/crash_worker.py.
"""

from __future__ import annotations

import contextlib
import fnmatch
import hashlib
import json
import logging
import os
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

FAULTS_ENV = "DIAOS_FAULTS"
FAULT_LOG_ENV = "DIAOS_FAULT_LOG"

# Faults that replace the response without calling the service.
ERROR_FAULTS = {
    "http_500": 500,
    "http_502": 502,
    "http_503": 503,
    "http_429": 429,
}
TIMEOUT_FAULTS = {"timeout", "connection_error"}
# Faults that call the service (or the recording) and then change the response.
BODY_FAULTS = {
    "empty_result",        # S3: JSON lists emptied, Atom/XML entries removed
    "truncated_body",      # S3: body cut off
    "llm_truncated_json",  # S4: the LLM's message content cut in half
    "llm_wrong_schema",    # S4: the LLM's message content replaced by valid JSON of the wrong shape
    "placeholder_pdf",     # S6: a PDF replaced by placeholder content
}
FAULTS = set(ERROR_FAULTS) | TIMEOUT_FAULTS | BODY_FAULTS

RETRY_AFTER_SECONDS = "1"
PLACEHOLDER_PDF = b"%PDF-1.4\n% placeholder: content not available\n%%EOF\n"


class FaultConfigError(Exception):
    """The fault configuration is invalid."""


@dataclass
class FaultRule:
    fault: str
    scenario: str = ""
    hosts: List[str] = field(default_factory=lambda: ["*"])
    path: str = "*"
    rate: float = 1.0
    after: int = 0
    max: Optional[int] = None
    fraction: float = 0.5

    def __post_init__(self) -> None:
        if self.fault not in FAULTS:
            raise FaultConfigError(f"Unknown fault '{self.fault}'. Known: {', '.join(sorted(FAULTS))}")
        if not 0 <= self.rate <= 1:
            raise FaultConfigError(f"rate must be between 0 and 1, got {self.rate}")
        if not 0 <= self.fraction < 1:
            raise FaultConfigError(f"fraction must be at least 0 and below 1, got {self.fraction}")
        if isinstance(self.hosts, str):
            self.hosts = [self.hosts]

    def matches(self, host: str, path: str) -> bool:
        return any(fnmatch.fnmatch(host, pattern) for pattern in self.hosts) and fnmatch.fnmatch(path, self.path)


@dataclass
class FaultConfig:
    rules: List[FaultRule]
    seed: int = 0
    log: Optional[str] = None


def load_config(source: Optional[str] = None) -> Optional[FaultConfig]:
    """Read the configuration from `source` or DIAOS_FAULTS: a file path or inline JSON. None: no faults."""
    source = source if source is not None else os.getenv(FAULTS_ENV)
    if not source or not source.strip():
        return None
    text = source.strip()
    if not text.startswith("{"):
        path = Path(text).expanduser()
        if not path.exists():
            raise FaultConfigError(f"Fault configuration {path} does not exist")
        text = path.read_text(encoding="utf-8")
    try:
        if text.lstrip().startswith("{"):
            data = json.loads(text)
        else:
            import yaml

            data = yaml.safe_load(text)
    except Exception as error:
        raise FaultConfigError(f"Fault configuration is not valid JSON or YAML: {error}") from error
    return config_from_dict(data)


def config_from_dict(data: Dict[str, Any]) -> FaultConfig:
    if not isinstance(data, dict) or not isinstance(data.get("rules"), list):
        raise FaultConfigError("Fault configuration needs a 'rules' list")
    try:
        rules = [FaultRule(**rule) for rule in data["rules"]]
    except TypeError as error:
        raise FaultConfigError(f"Invalid fault rule: {error}") from error
    return FaultConfig(rules=rules, seed=int(data.get("seed", 0)), log=data.get("log"))


class FaultInjector:
    """Decides which request gets which fault and logs every injected fault."""

    def __init__(self, config: FaultConfig, log_path: Optional[str] = None):
        self.config = config
        log = log_path or os.getenv(FAULT_LOG_ENV) or config.log
        self.log_path = Path(log).expanduser() if log else None
        self._lock = threading.Lock()
        self._matched = [0] * len(config.rules)
        self._injected = [0] * len(config.rules)
        self._seen: Dict[str, int] = {}
        self.injected: List[dict] = []

    def choose(self, method: str, url: str, body: bytes) -> Optional[FaultRule]:
        """The rule whose fault this request gets, or None. The first rule that fires wins."""
        parts = urlsplit(url)
        host, path = parts.hostname or "", parts.path or "/"
        request_key = hashlib.sha256(f"{method.upper()} {url}".encode() + b"\0" + (body or b"")).hexdigest()
        with self._lock:
            occurrence = self._seen.get(request_key, 0)
            self._seen[request_key] = occurrence + 1
            for index, rule in enumerate(self.config.rules):
                if not rule.matches(host, path):
                    continue
                self._matched[index] += 1
                if self._matched[index] <= rule.after:
                    continue
                if rule.max is not None and self._injected[index] >= rule.max:
                    continue
                if not self._fires(index, rule, request_key, occurrence):
                    continue
                self._injected[index] += 1
                self._log(rule, method, url)
                return rule
        return None

    def _fires(self, index: int, rule: FaultRule, request_key: str, occurrence: int) -> bool:
        if rule.rate >= 1:
            return True
        if rule.rate <= 0:
            return False
        digest = hashlib.sha256(f"{self.config.seed}|{index}|{request_key}|{occurrence}".encode()).digest()
        return int.from_bytes(digest[:8], "big") / 2**64 < rule.rate

    def _log(self, rule: FaultRule, method: str, url: str) -> None:
        entry = {
            "time": datetime.now(timezone.utc).isoformat(),
            "scenario": rule.scenario,
            "fault": rule.fault,
            "method": method.upper(),
            "url": url,
        }
        self.injected.append(entry)
        logger.warning(f"Injected fault {rule.fault} ({rule.scenario or 'no scenario'}) into {method.upper()} {url}")
        if self.log_path:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.log_path.open("a", encoding="utf-8") as file:
                file.write(json.dumps(entry) + "\n")


# --- changing response bodies -------------------------------------------------------------


def _empty_lists(value: Any) -> Any:
    if isinstance(value, list):
        return []
    if isinstance(value, dict):
        return {key: _empty_lists(item) for key, item in value.items()}
    return value


def _empty_result(body: bytes, content_type: str) -> bytes:
    if "json" in content_type or body.lstrip()[:1] in (b"{", b"["):
        try:
            return json.dumps(_empty_lists(json.loads(body))).encode()
        except ValueError:
            return b""
    if "xml" in content_type or body.lstrip().startswith(b"<"):
        import re

        without_entries = re.sub(rb"<entry\b.*?</entry>\s*", b"", body, flags=re.S)
        return re.sub(rb"(<opensearch:totalResults[^>]*>)\d+(</opensearch:totalResults>)", rb"\g<1>0\g<2>", without_entries)
    return b""


def _change_llm_content(body: bytes, change: Callable[[str], str]) -> bytes:
    """Apply `change` to every message content of an OpenAI chat completion."""
    try:
        data = json.loads(body)
    except ValueError:
        return body
    for choice in data.get("choices", []) if isinstance(data, dict) else []:
        message = choice.get("message") or {}
        if isinstance(message.get("content"), str):
            message["content"] = change(message["content"])
    return json.dumps(data).encode()


def change_body(rule: FaultRule, body: bytes, content_type: str) -> bytes:
    if rule.fault == "empty_result":
        return _empty_result(body, content_type)
    if rule.fault == "truncated_body":
        return body[: int(len(body) * rule.fraction)]
    if rule.fault == "llm_truncated_json":
        return _change_llm_content(body, lambda content: content[: len(content) // 2])
    if rule.fault == "llm_wrong_schema":
        return _change_llm_content(body, lambda content: json.dumps({"unexpected": "shape"}))
    if rule.fault == "placeholder_pdf":
        return PLACEHOLDER_PDF
    raise AssertionError(rule.fault)


# --- patching the HTTP clients ------------------------------------------------------------


def _patch_requests(injector: FaultInjector, stack: contextlib.ExitStack) -> None:
    import requests

    original_send = requests.Session.send

    def send(session: Any, request: Any, **kwargs: Any) -> Any:
        body = request.body or b""
        body = body.encode() if isinstance(body, str) else body
        rule = injector.choose(request.method, request.url, body if isinstance(body, bytes) else b"")
        if rule is None:
            return original_send(session, request, **kwargs)
        if rule.fault == "timeout":
            raise requests.exceptions.ReadTimeout(f"Injected timeout ({rule.scenario})", request=request)
        if rule.fault == "connection_error":
            raise requests.exceptions.ConnectionError(f"Injected connection error ({rule.scenario})", request=request)
        if rule.fault in ERROR_FAULTS:
            response = requests.Response()
            response.status_code = ERROR_FAULTS[rule.fault]
            response.reason = f"Injected {rule.fault}"
            response._content = json.dumps({"error": f"injected {rule.fault}"}).encode()
            response.headers["Content-Type"] = "application/json"
            if rule.fault == "http_429":
                response.headers["Retry-After"] = RETRY_AFTER_SECONDS
            response.url = request.url
            response.request = request
            return response
        response = original_send(session, request, **kwargs)
        response._content = change_body(rule, response.content, response.headers.get("Content-Type", ""))
        response.headers.pop("Content-Encoding", None)
        response.headers["Content-Length"] = str(len(response._content))
        return response

    requests.Session.send = send
    stack.callback(setattr, requests.Session, "send", original_send)


def _httpx_error_response(httpx: Any, rule: FaultRule, request: Any) -> Any:
    headers = {"Content-Type": "application/json"}
    if rule.fault == "http_429":
        headers["Retry-After"] = RETRY_AFTER_SECONDS
    return httpx.Response(
        ERROR_FAULTS[rule.fault],
        headers=headers,
        content=json.dumps({"error": f"injected {rule.fault}"}).encode(),
        request=request,
    )


def _httpx_raise(httpx: Any, rule: FaultRule, request: Any) -> None:
    if rule.fault == "timeout":
        raise httpx.ReadTimeout(f"Injected timeout ({rule.scenario})", request=request)
    raise httpx.ConnectError(f"Injected connection error ({rule.scenario})", request=request)


def _httpx_changed(httpx: Any, rule: FaultRule, response: Any, body: bytes) -> Any:
    headers = [(k, v) for k, v in response.headers.items() if k.lower() not in ("content-encoding", "content-length")]
    new_body = change_body(rule, body, response.headers.get("content-type", ""))
    return httpx.Response(response.status_code, headers=headers, content=new_body, request=response.request)


def _httpx_request_body(request: Any) -> bytes:
    try:
        return request.content
    except Exception:  # a streamed request body that was not read; match on method and URL only
        return b""


def _patch_httpx(injector: FaultInjector, stack: contextlib.ExitStack) -> None:
    import httpx

    original_send = httpx.Client.send
    original_async_send = httpx.AsyncClient.send

    def send(client: Any, request: Any, **kwargs: Any) -> Any:
        rule = injector.choose(request.method, str(request.url), _httpx_request_body(request))
        if rule is None:
            return original_send(client, request, **kwargs)
        if rule.fault in TIMEOUT_FAULTS:
            _httpx_raise(httpx, rule, request)
        if rule.fault in ERROR_FAULTS:
            return _httpx_error_response(httpx, rule, request)
        response = original_send(client, request, **kwargs)
        body = response.read()
        response.close()
        return _httpx_changed(httpx, rule, response, body)

    async def async_send(client: Any, request: Any, **kwargs: Any) -> Any:
        rule = injector.choose(request.method, str(request.url), _httpx_request_body(request))
        if rule is None:
            return await original_async_send(client, request, **kwargs)
        if rule.fault in TIMEOUT_FAULTS:
            _httpx_raise(httpx, rule, request)
        if rule.fault in ERROR_FAULTS:
            return _httpx_error_response(httpx, rule, request)
        response = await original_async_send(client, request, **kwargs)
        body = await response.aread()
        await response.aclose()
        return _httpx_changed(httpx, rule, response, body)

    httpx.Client.send = send
    httpx.AsyncClient.send = async_send
    stack.callback(setattr, httpx.Client, "send", original_send)
    stack.callback(setattr, httpx.AsyncClient, "send", original_async_send)


@contextlib.contextmanager
def fault_injection(config: Optional[FaultConfig] = None, log_path: Optional[str] = None) -> Iterator[Optional[FaultInjector]]:
    """
    Inject the configured faults into all HTTP calls made inside this context.

    `config` defaults to DIAOS_FAULTS. Yields the injector (its `injected` list holds every fault
    injected so far), or None when no faults are configured.
    """
    config = config if config is not None else load_config()
    if config is None or not config.rules:
        yield None
        return
    injector = FaultInjector(config, log_path)
    logger.warning(f"Fault injection on: {len(config.rules)} rule(s), seed {config.seed}")
    with contextlib.ExitStack() as stack:
        _patch_requests(injector, stack)
        _patch_httpx(injector, stack)
        yield injector
    logger.warning(f"Fault injection off: {len(injector.injected)} fault(s) injected")
