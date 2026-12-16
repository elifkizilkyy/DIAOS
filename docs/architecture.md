# Architecture

This describes the code as it is **today**: the general research agent we inherited. The
citation verifier we are building is described in [requirements.md](requirements.md). Add its
design to this file (section "Citation verifier") as it gets built.

Keep this file about structure and responsibilities. Avoid line numbers, which go stale.
Update it in the same PR as any change to workflows, activities, the worker or the client–worker
interface.

## Services (`docker-compose.yml`)

| Service | Port | Role |
|---|---|---|
| `postgresql` | 5432 | Temporal persistence (user/pass `temporal`) |
| `temporal` | 7233 | Temporal server (`auto-setup` image) |
| `temporal-ui` | 8080 | Web UI: inspect workflow histories, retries, failures |
| `grobid` | 8070 | GROBID 0.9.1 (CRF models): PDF to TEI XML for `src/extraction/`. The worker reaches it through `GROBID_URL` |
| `temporal-worker` | – | Python worker, runs `uv run worker`, mounts `src/` read-only |
| `redis` | 6379 | Started but not used by the worker yet |
| client | 3000 | Next.js app (`temporal-client/`), run separately with bun |

Task queue: `research-agent-queue` (env `TEMPORAL_TASK_QUEUE`, hard-coded in the client).

## Request flow

```
Next.js chat  ──workflow.start(ResearchWorkflow)──▶  Temporal server  ◀──polls──  Python worker
 app/(chat)/api/chat/route.ts                                                    src/worker.py
       │
       └─ UI polls  app/(chat)/api/research/status/[workflowId]
                    app/(chat)/api/research/poll/[workflowId]
                    (describe() + result() on the workflow handle)
                    hooks/use-research-polling.ts, components/research-activity-monitor.tsx
```

## Worker (`temporal-worker/src/`)

- `worker.py`: connects to Temporal and registers `ResearchWorkflow` plus six activities.
  Anything new must be registered here.
- `workflows/research_workflow.py`, `ResearchWorkflow` is an LLM-driven loop:
  1. `llm_plan_research`: the LLM makes a research plan.
  2. Up to 10 iterations of: `get_available_tools`, then `llm_analyze` (the LLM picks the next
     tool or `complete`), then `validate_tool_usage`, then `dynamic_tool_activity`. Results are
     folded into `research_context` by `_update_context_with_results`.
  3. `llm_analyze(..., "summarize")` produces the final summary.
  - Query `get_current_status`, signal `update_research_focus`.
  - The order of steps is chosen by the LLM at runtime. This is why the verifier will be a
    separate fixed-order workflow: runs must be comparable.
- `activities/`
  - `llm_activities.py`: OpenAI (`gpt-4.1-mini`) calls in JSON mode.
  - `dynamic_tool_activity.py`: maps a tool name to a handler through an `if/elif` chain with lazy
    imports (to stay out of the workflow sandbox), then runs it.
  - `tool_registry_activities.py`: tool descriptions and validation for the LLM.
- `tools/`: plain async functions taking `args: dict`.
  - `arxiv_client_mcp.py`: arXiv search, download, read and metadata, through an arXiv MCP server
    with a fallback to the `arxiv` package.
  - `citation_analyzer.py`: `extract_citations`, `analyze_citation_network`.
  - `pdf_processor.py`: pdfplumber text and section extraction.
  - `semantic_search.py`: TF-IDF and Jaccard similarity against a built-in sample corpus.
  - `registry.py`: an older registry duplicating `tool_registry_activities.py`.
- `config/arxiv_config.py`: arXiv/MCP settings.
- `extraction/`: a paper's references and the sentences citing each one, from the PDF through
  GROBID (issue #21). Not registered in the worker yet; the verifier workflow will call it from an
  activity.
  - `extract_references_and_citations(pdf_path)` in `__init__.py` runs four stages in order:
    1. GROBID's own links, as parsed by us (wrong sentence splits repaired, references extracted
       twice collapsed);
    2. author-year links corrected;
    3. the markers GROBID left unlinked, linked;
    4. the markers GROBID left as plain text (tables, captions, labels), found and linked.
  - `grobid_extraction.py`: the GROBID call (`GROBID_URL`) and the TEI parsing.
    `citation_linking.py`: links on exact matches only; ambiguous markers stay unlinked.
  - **Errors:** a GROBID failure raises (`raise_for_status`); nothing is caught, so a future
    activity's retries see it.
  - **Measured and improved** with the `improve-extraction` skill (`.claude/skills/`). The numbers
    are in `experiments/extraction/results.md`.
- `recording.py`: record and replay of external HTTP calls (see below). `worker.py` runs the
  worker inside it.

Adding a tool currently means touching three places: the handler chain in
`dynamic_tool_activity.py`, the descriptions in `tool_registry_activities.py`, and `registry.py`.

## Record and replay (`recording.py`, #13, REQ-M-03)

The free APIs and the LLM change and fail on their own, so two live runs are not comparable.
Every external HTTP response is recorded once and replayed, so the clean run and every fault run
see the same world. It works at the HTTP level (vcrpy patches `requests` and `httpx`; the OpenAI
SDK uses `httpx`), so the code under test is not changed and the same layer serves the baseline
and the verifier.

| `DIAOS_HTTP_MODE` | Behaviour |
|---|---|
| `live` (default) | Nothing is patched. |
| `record` | Real calls; every request and response is added to the recording. Requests already recorded are replayed, so a recording can be extended. |
| `replay` | No network. A request without a recording raises an error, so the activity fails loudly. |

`DIAOS_RECORDING` names the recording file (YAML), required for `record` and `replay`.

```bash
cd temporal-worker
# record once (network and API keys needed)
DIAOS_HTTP_MODE=record DIAOS_RECORDING=~/diaos-recordings/pilot.yaml uv run worker
# replay (no network)
DIAOS_HTTP_MODE=replay DIAOS_RECORDING=~/diaos-recordings/pilot.yaml uv run worker
```

- **Matching** is on method, URL (including query) and body. The LLM request body contains the
  whole prompt, so a replay only matches while the earlier answers, and therefore the prompts,
  are the same. A retried request gets the same recorded answer again.
- **Secrets** (`Authorization` and similar headers, `api_key`-style query parameters) are removed
  before writing.
- **The arXiv MCP server is off outside live mode.** It runs as a separate process, whose calls
  cannot be recorded, so the arXiv tools use their direct API path (`arxiv` package) instead. The
  baseline is therefore measured on that path.
- **Local state also matters.** Downloaded papers are cached in `ARXIV_STORAGE_PATH`; start every
  recorded or replayed run with an empty directory, or the replay skips requests that the
  recording expects.
- **Run the worker locally** (as above) for recorded runs. The `docker-compose` worker does not
  pass `DIAOS_*` variables through yet.
- **Keep recordings out of the repository** (they are large, and LLM answers may quote papers).
- Simulated latency and rate limits for load tests are not part of this layer; they belong to
  fault injection (#14).

## Known reliability problems (the "before" state; measure these first, then fix)

| Problem | Where | Effect | Scenario |
|---|---|---|---|
| Every activity and tool catches `Exception` and returns `{"success": False, ...}` | activities, tools | Temporal never sees a failure, so `RetryPolicy` never fires | 2 |
| `llm_analyze` returns `{"action": "complete"}` on any error | `llm_activities.py` | An LLM or API failure ends the loop early, and the run reports `success: True` | 4 |
| `llm_plan_research` returns a fallback plan on error | `llm_activities.py` | Silent degradation | 4 |
| `ResearchWorkflow.run` wraps everything in `try/except` and returns `success: False` | `research_workflow.py` | Temporal marks the workflow COMPLETED, not FAILED | 1, 2 |
| Citation network is simulated (`_simulate_cited_papers`, `_simulate_citing_papers`) | `citation_analyzer.py` | Output is fabricated | 5 |
| arXiv download fallback writes `"fake pdf content for testing"` and fake metadata | `arxiv_client_mcp.py` | Corrupted data flows downstream | 6 |
| Similarity search compares against a built-in sample corpus | `semantic_search.py` | Results are not real papers | 6 |
| Most activities don't set heartbeats, idempotency keys or a non-retryable error split | activities | Crash resume and duplicate detection are untested | 1 |

## Tests

```bash
cd temporal-worker
uv run pytest tests/unit -v          # unit tests for tools
./scripts/test.sh                    # unit, integration and coverage modes
```

`tests/unit/test_recording.py` covers record and replay against a local HTTP server, so it needs
no network. There are no workflow-level tests (Temporal test environment) or fault-injection
tests yet.

## Citation verifier

_Planned design, not built yet._ Update this section as parts land: the data models, cache, rate
limiter and record-and-replay layer. Requirements are in [requirements.md](requirements.md).

### Structure

One request starts a **batch workflow**. It runs one **child workflow per paper**, and inside it
there are **activities per step and per reference**. A single paper is a batch of one.

The activity is Temporal's unit of retry and of recorded progress, so we keep activities small:

| Concern | Why per-reference activities |
|---|---|
| S1 crash resume | Completed references stay in history. Only the reference in progress reruns, so references are not processed twice. |
| S2 retries | A failed lookup retries only that lookup, not the whole paper. |
| S7 `could_not_verify` | Each reference records which sources answered and which failed. |
| S8 rate limits | Each source lookup is its own activity and can be rate-limited per source. |
| Debugging | The Temporal UI shows exactly which reference and step failed. |

The steps run in a fixed order with no LLM-chosen control flow (REQ-F-01). References may run in
parallel, but results are ordered by reference index, so clean and faulty runs compare directly.
For scale: about 50 references times about 8 activities is roughly 400 activities per paper, well
within Temporal's history limits.

### Flow

The flow chart, with the owner of each step and the failure scenarios it must handle, is in
**[citation-verifier-flow.md](citation-verifier-flow.md)**.

In short: `fetch_paper`, then step 1 (`extract_references`), then for each reference step 2a
(the source lookups, the deterministic match and the existence verdict), then step 2b, which runs
only if the reference is `verified` (`get_full_text`, `judge_claim`). `build_report` runs after
all references.

### Rules the flow enforces

- **Step 2b runs only when step 2a returns `verified`.** Claim support for a paper that may not
  exist would be a verdict without evidence.
- **`verified` comes only from the deterministic match** (REQ-F-05). An LLM may propose a
  candidate for hard cases, but it never decides alone, and every overrule is logged (REQ-F-06).
- **`could_not_verify` is not `not_found`.** If every source failed after retries, the verdict is
  `could_not_verify`. Empty or partial results count as "source could not answer", not as "paper
  does not exist" (S3, S7).
- **No automatic download of paywalled papers** (REQ-C-01). `fetch_paper` and `get_full_text` use
  open access, or test-set files downloaded by hand. Without a full text, claim support is mostly
  `cannot_tell`.
- **Activities raise errors instead of returning error dicts**, and every activity call has a
  bounded retry policy and timeout (see #8, #11).
- **Failed lookups are never cached** (REQ-F-11, S9).

### Where failure scenarios hit

| Step | Scenarios |
|---|---|
| `fetch_paper` | S2, S6 (corrupted or placeholder PDF) |
| `extract_references` | S3 (references missed), S4 (if an LLM parses) |
| Source lookups | S2, S3, S7, S8, S9 |
| Deterministic match and existence verdict | S3, S5 |
| `get_full_text`, `judge_claim` | S4, S5, S6 |
| Whole workflow | S1 (crash at any point) |

### Ownership and interfaces

| Part | Owner | Issues |
|---|---|---|
| Batch workflow, concurrency, cache, rate limits | Elif | #30, #19, #31 |
| `fetch_paper`, source lookups, fallback, crash resume | Elif | #15, #16, #17, #18 |
| `extract_references` | Dellwyn | #21 |
| Deterministic match, existence verdict | Dellwyn | #22, #23 |
| `get_full_text`, `judge_claim` | Dellwyn | #24 |
| `build_report` | Dellwyn | #25 |
| Workflow skeleton and data models | shared | #27 |

The interface between the two halves is the **normalised source record** that the lookups return
and the match check consumes (title, authors, year, DOI, arXiv ID, venue, source, raw record).
Agree its fields in #27 before building either side.
