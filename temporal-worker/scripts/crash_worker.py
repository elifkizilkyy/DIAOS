"""
S1: crash the worker mid-run and restart it (issue #14, REQ-M-07).

Starts the worker command, kills it with SIGKILL (no clean shutdown, like a crashed machine)
after a delay, waits, starts it again, and repeats. The last start keeps running until the
command ends on its own or you press Ctrl+C. Every crash is appended to the fault log, in the
same format as the HTTP faults (src/reliability/faults.py).

From temporal-worker/, start the workflow (client or Temporal UI) and run:

    uv run python scripts/crash_worker.py --after 20 --times 2 -- uv run worker

The worker's other settings (DIAOS_HTTP_MODE, DIAOS_FAULTS, ...) are passed through unchanged,
so a crash can be combined with replay and with HTTP faults.
"""

import argparse
import json
import os
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path


def log_crash(log_path, number, pid, after):
    entry = {
        "time": datetime.now(timezone.utc).isoformat(),
        "scenario": "S1",
        "fault": "worker_crash",
        "crash": number,
        "pid": pid,
        "after_seconds": after,
    }
    print(f"[crash_worker] killed worker pid {pid} after {after}s (crash {number})", flush=True)
    if log_path:
        path = Path(log_path).expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(entry) + "\n")
    return entry


def run(command, after, times, restart_delay, log_path):
    """Returns the exit code of the last worker start."""
    crashes = []
    for number in range(1, times + 1):
        process = subprocess.Popen(command, start_new_session=True)
        try:
            process.wait(timeout=after)
            print(f"[crash_worker] worker ended on its own (code {process.returncode}) before crash {number}", flush=True)
            return process.returncode
        except subprocess.TimeoutExpired:
            # Kill the whole process group, so `uv run` and the worker below it both die.
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
            crashes.append(log_crash(log_path, number, process.pid, after))
        time.sleep(restart_delay)

    process = subprocess.Popen(command, start_new_session=True)
    print(f"[crash_worker] {len(crashes)} crash(es) done, worker running again (pid {process.pid})", flush=True)
    try:
        return process.wait()
    except KeyboardInterrupt:
        os.killpg(process.pid, signal.SIGTERM)
        return process.wait()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--after", type=float, default=20, help="seconds the worker runs before each crash")
    parser.add_argument("--times", type=int, default=1, help="number of crashes")
    parser.add_argument("--restart-delay", type=float, default=2, help="seconds between a crash and the restart")
    parser.add_argument("--log", default=os.getenv("DIAOS_FAULT_LOG"), help="fault log (JSONL), default DIAOS_FAULT_LOG")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="worker command after --")
    args = parser.parse_args(argv)
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        parser.error("give the worker command after --, e.g. -- uv run worker")
    return run(command, args.after, args.times, args.restart_delay, args.log)


if __name__ == "__main__":
    sys.exit(main())
