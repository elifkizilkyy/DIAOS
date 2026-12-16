"""
Record and replay of external HTTP calls (issue #13, REQ-M-03).

The free APIs (arXiv, OpenAlex, Crossref, DBLP) and the LLM change and fail on their own, so two
live runs on the same input are not comparable. Every external HTTP response is recorded once
and then replayed, so the clean run and every fault run see exactly the same world.

The mode comes from the environment:

    DIAOS_HTTP_MODE   live (default) | record | replay
    DIAOS_RECORDING   path of the recording file (YAML), required for record and replay

- live:   nothing is patched, the code talks to the real services.
- record: real calls are made and every request and response is written to the recording.
          Requests already in the recording are replayed, so a recording can be extended.
- replay: no network. Every request must be in the recording. A request that is not raises
          vcrpy's CannotOverwriteExistingCassetteException, so the activity fails loudly.

It works at the HTTP level (vcrpy patches `requests` and `httpx`), so the code under test is not
changed and the same layer serves the baseline and the verifier. The arXiv MCP server runs as a
separate process, whose calls cannot be recorded; in record and replay mode the arXiv tools use
their direct API path instead (see `uses_live_network`).

API keys and similar secrets are removed before anything is written.
"""

from __future__ import annotations

import contextlib
import logging
import os
from pathlib import Path
from typing import Any, Iterator, Optional

logger = logging.getLogger(__name__)

MODE_ENV = "DIAOS_HTTP_MODE"
RECORDING_ENV = "DIAOS_RECORDING"
MODES = ("live", "record", "replay")

# Never write these to a recording.
SECRET_HEADERS = ["authorization", "x-api-key", "api-key", "openai-organization", "openai-project", "cookie", "set-cookie"]
SECRET_QUERY_PARAMETERS = ["api_key", "apikey", "key", "token", "access_token"]

# vcrpy's record modes for our modes.
_VCR_RECORD_MODE = {"record": "new_episodes", "replay": "none"}

class RecordingError(Exception):
    """The recording configuration is invalid (wrong mode, missing file)."""


def current_mode() -> str:
    """The HTTP mode from the environment; `live` when not set."""
    mode = os.getenv(MODE_ENV, "live").strip().lower()
    if mode not in MODES:
        raise RecordingError(f"{MODE_ENV} must be one of {', '.join(MODES)}, got '{mode}'")
    return mode


def uses_live_network() -> bool:
    """True in live mode. Code that bypasses HTTP (e.g. a subprocess) must not run otherwise."""
    return current_mode() == "live"


@contextlib.contextmanager
def http_recording(mode: Optional[str] = None, recording: Optional[str] = None) -> Iterator[Optional[Any]]:
    """
    Record or replay all HTTP calls made inside this context.

    Arguments default to DIAOS_HTTP_MODE and DIAOS_RECORDING. Yields the vcrpy cassette, or None
    in live mode.
    """
    mode = (mode or current_mode()).strip().lower()
    if mode not in MODES:
        raise RecordingError(f"mode must be one of {', '.join(MODES)}, got '{mode}'")

    if mode == "live":
        yield None
        return

    recording = recording or os.getenv(RECORDING_ENV)
    if not recording:
        raise RecordingError(f"{RECORDING_ENV} must name a recording file in {mode} mode")
    path = Path(recording).expanduser().resolve()

    if mode == "replay" and not path.exists():
        raise RecordingError(f"Recording {path} does not exist, so it cannot be replayed")
    path.parent.mkdir(parents=True, exist_ok=True)

    import vcr  # imported here so live mode does not need it

    recorder = vcr.VCR(
        record_mode=_VCR_RECORD_MODE[mode],
        match_on=["method", "scheme", "host", "port", "path", "query", "body"],
        filter_headers=SECRET_HEADERS,
        filter_query_parameters=SECRET_QUERY_PARAMETERS,
        decode_compressed_response=True,
    )

    logger.info(f"HTTP {mode} mode, recording: {path}")
    # A retried request gets the same response again, as a live service usually would.
    with recorder.use_cassette(str(path), allow_playback_repeats=True) as cassette:
        yield cassette

