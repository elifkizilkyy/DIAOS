"""
Demo: the real arXiv search tool under each injected fault (#13, #14).

1. Records one real arXiv search (needs network, no API key).
2. Replays it without faults: same papers, no network.
3. Replays it once per fault configuration and prints what the tool returns.

From temporal-worker/:

    uv run python scripts/fault_demo.py
    uv run python scripts/fault_demo.py --query "graph neural networks"

The recording and fault logs go to a temporary folder (printed at the end), outside the repo.
"""

import argparse
import asyncio
import logging
import os
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.reliability.faults import config_from_dict, fault_injection, load_config  # noqa: E402
from src.reliability.recording import http_recording  # noqa: E402

FAULT_DIR = Path(__file__).resolve().parents[1] / "faults"
CASES = [
    ("S2: API errors, 429, timeouts (20% each)", "S2-api-errors.yaml"),
    ("S2: every arXiv call rate-limited (429)", {"seed": 1, "rules": [{"scenario": "S2", "fault": "http_429", "hosts": ["export.arxiv.org"]}]}),
    ("S3: empty result", {"seed": 1, "rules": [{"scenario": "S3", "fault": "empty_result", "hosts": ["export.arxiv.org"]}]}),
    ("S3: truncated answer", {"seed": 1, "rules": [{"scenario": "S3", "fault": "truncated_body", "hosts": ["export.arxiv.org"]}]}),
    ("S7: all sources down", "S7-all-sources-down.yaml"),
]


async def search(query):
    from src.tools.arxiv_client_mcp import arxiv_search_papers

    return await arxiv_search_papers({"query": query, "max_results": 5})


def describe(result):
    papers = result.get("papers") or []
    line = f"success={result.get('success')}  papers={len(papers)}"
    if result.get("error"):
        line += f"  error={str(result['error'])[:100]!r}"
    return line


def run_case(label, mode, recording, query, fault_file=None, log=None):
    if isinstance(fault_file, dict):
        config = config_from_dict(fault_file)
    else:
        config = load_config(str(FAULT_DIR / fault_file)) if fault_file else None
    # The arXiv tool reads the mode from the environment to decide whether it may start the MCP
    # server (whose calls bypass the recording), so set it there too.
    os.environ["DIAOS_HTTP_MODE"] = mode
    try:
        with http_recording(mode, str(recording)), fault_injection(config, log_path=log) as injector:
            outcome = describe(asyncio.run(search(query)))
        injected = len(injector.injected) if injector else 0
    except Exception as error:  # the tool raised instead of returning a result
        outcome, injected = f"RAISED {type(error).__name__}: {str(error)[:100]}", "?"
    print(f"{label:<45} {outcome}   (faults injected: {injected})")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--query", default="attention is all you need")
    parser.add_argument("--dir", default=None, help="folder for the recording and fault logs (default: a temp folder)")
    args = parser.parse_args()

    logging.basicConfig(level=os.getenv("DEMO_LOG","ERROR"))
    folder = Path(args.dir or tempfile.mkdtemp(prefix="diaos-fault-demo-")).expanduser()
    folder.mkdir(parents=True, exist_ok=True)
    recording = folder / "arxiv.yaml"
    os.environ["ARXIV_STORAGE_PATH"] = str(folder / "papers")

    print(f"Query: {args.query!r}\n")
    if not recording.exists():
        run_case("record (live arXiv, saved to the recording)", "record", recording, args.query)
        if not recording.exists():
            sys.exit("Nothing was recorded (no network to arXiv?). Stopping.")
    run_case("replay, no faults", "replay", recording, args.query)
    for label, fault_file in CASES:
        name = fault_file.removesuffix(".yaml") if isinstance(fault_file, str) else re.sub(r"[^A-Za-z0-9]+", "-", label).strip("-")
        log = folder / f"{name}.jsonl"
        run_case(f"replay + {label}", "replay", recording, args.query, fault_file, str(log))

    print(f"\nRecording and fault logs: {folder}")
    print("Each <scenario>.jsonl lists the requests that got a fault.")


if __name__ == "__main__":
    main()
