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

- `worker.py`: connects to Temporal and registers `ResearchWorkflow` and `ReferenceLookupWorkflow`
  plus thirteen activities (six for the research workflow, two lookups each for Crossref, OpenAlex
  and arXiv, one for DBLP).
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
  - `llm_activities.py`: LLM calls in JSON mode through the OpenAI SDK. The model is
    `LLM_MODEL` (default `gpt-4.1-mini`), the key `LLM_API_KEY`, and `LLM_BASE_URL` points the SDK at
    any endpoint with the OpenAI API (default OpenAI; e.g. RWTH KI:connect, Ollama, vLLM).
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
- `lookup/`: reference lookup in the literature sources (issue #15). Run per reference by
  `ReferenceLookupWorkflow` for now; the verifier workflow (#27) will call the same finder.
  - `models.py`: the interface agreed in #15 between extraction/matching and the source clients:
    `ReferenceQuery` in, `SourceOutcome` per source and question out, with `SourceRecord`
    candidates that keep the source's own record as `raw` (the evidence, REQ-F-08).
  - Each outcome is `answered` (records, or `[]` for "the source knows no such paper"), `failed`
    (the source could not answer after all retries) or `skipped` (not asked, with the reason).
    Only `answered` with `[]` is evidence for `not_found`; `failed` leads to `could_not_verify`.
  - Clients raise `SourceError` with a fixed `error_type`: `timeout`, `rate_limited`,
    `server_error`, `unreachable` and `bad_response` are retried; `bad_request` and `blocked`
    (a bot-protection page instead of data; never bypassed) are not.
  - `crossref.py`: DOI lookup (`/works/{doi}`; a 404 is an answer with no records) and search
    with the reference as printed (`query.bibliographic`, top 5). A search that reports results
    but delivers no items is `bad_response`, not "none found" (an emptied answer, S3).
    `CONTACT_EMAIL` puts the requests in Crossref's polite pool (10/s for DOIs, 3/s for searches,
    3 at a time; without it 5/s and 1/s, one at a time).
  - `openalex.py`: lookup by DOI, arXiv ID or PMID (`/works/doi:…`, `/works/arxiv:…`,
    `/works/pmid:…`; free; a 404 is an answer with no records) and search by title, or by the
    reference as printed when there is no title (`search=`, top 5, at most 300 characters). An
    arXiv ID finds the work holding arXiv's DOI, so preprints are covered. Only the fields a
    candidate needs are requested (`select`). `OPENALEX_API_KEY` goes in an `Authorization`
    header, never the URL. Searches cost $0.001 of a daily budget of $1 with a key ($0.10
    without), about 1,000 a day; a spent budget answers 429 (`daily_budget`).
  - `arxiv.py`: lookup by arXiv ID (`id_list`; also from arXiv's DOI `10.48550/arXiv.<id>`; old
    and new style ids, versions dropped) and search by title (the title as a phrase, `ti:"..."`, top 5; if that finds nothing, once
    more with its meaningful words, for references that word the title slightly differently;
    never every word with AND, since arXiv drops stop words and such a query finds nothing).
    arXiv matches whole words, so a misspelled title finds nothing there; Crossref and OpenAlex
    search fuzzily.
    arXiv answers in Atom XML and reports some errors inside a normal answer (an entry by
    "arXiv api core"), which the client raises as errors, never as papers. The client spaces its
    requests by 3 s within a worker process (arXiv's limit: one request every 3 s, one connection).
    Known limit: an answer emptied on the way (S3) looks exactly like "no such paper"; only
    asking other sources (#16) catches it.
  - `dblp.py`: search by title only (`/search/publ/api`, JSON, top 5; DBLP has no DOI lookup).
    Covers CS conferences and journals, including proceedings that Crossref and arXiv miss. The
    client absorbs DBLP's quirks (one author or one hit as an object, "Wei Wang 0001", titles
    ending in a period, string years) and spaces requests by 1 s: DBLP publishes no limit, so this
    is our own politeness setting. Since December 2026 every DBLP address answers automated API
    requests with an Anubis bot-protection page (HTTP 202, HTML); the client raises `blocked`
    and never tries to pass it (F-010).
  - `http.py`: the GET all clients share (JSON or text); it maps every way a request fails to an
    error type. `spacing.py`: keeps one source's requests apart within a worker process.
  - `activities/lookup_activities.py`: `crossref_lookup_doi`, `crossref_search`,
    `openalex_lookup_id` (DOI, else arXiv ID, else PMID), `openalex_search`, `arxiv_lookup_id`,
    `arxiv_search` (title only) and `dblp_search` (title only), one question each. They turn `SourceError` into Temporal errors (`type` = the error type, `non_retryable`
    for `bad_request`, a 429's `Retry-After` as the next retry delay) and define each source's
    retry policy and timeout for the workflow to use. arXiv DOIs (`10.48550/...`) are skipped: they are
    DataCite DOIs, not in Crossref.
  - `finder.py`, the paper finder: which sources to ask for one reference, and in which order.
    Pure logic with no Temporal or HTTP imports (it runs inside workflow code); the workflow
    passes in how to run one lookup.
    1. Identifier lookups first, in parallel: Crossref for a DOI (not arXiv's), OpenAlex for a
       DOI, arXiv ID or PMID, arXiv for an arXiv ID.
    2. If one of them returns a record with the reference's own DOI or arXiv ID, stop: the
       searches are recorded as `skipped` ("not needed: … returned the reference's own
       identifier"). A failed identifier lookup never stops the search.
    3. Otherwise the searches, in parallel: Crossref and OpenAlex (title, or the reference as
       printed), arXiv and DBLP (title only).
    4. Every source appears in the `LookupResult`: one it had nothing to ask is `skipped`
       ("nothing to ask"), a disabled one `skipped` with the reason.
    By default Crossref, OpenAlex and arXiv are asked; DBLP is off while it turns automated
    clients away (F-010). Deciding which candidate is the paper is matching's job (#22), not the
    finder's: it only gathers what the sources answered.
- `workflows/reference_lookup.py`, `ReferenceLookupWorkflow(query, sources=None) -> LookupResult`:
  runs the finder for one reference, each lookup as its activity with its source's timeout and
  retry policy. A lookup that still fails after its retries becomes a `failed` outcome with the
  client's error type (an activity timeout is `timeout`, any other error `bad_response`), never an
  empty answer, so it can't turn into `not_found` (REQ-F-04). Which sources are asked is a
  workflow argument rather than an environment variable, because workflow code must give the same
  result on every replay; pass `["crossref", "openalex", "arxiv", "dblp"]` to ask DBLP again.
- `reliability/`: measurement infrastructure, not application code. `recording.py` records and
  replays external HTTP calls, `faults.py` injects faults (both below). `worker.py` runs the
  worker inside both.

Adding a tool currently means touching three places: the handler chain in
`dynamic_tool_activity.py`, the descriptions in `tool_registry_activities.py`, and `registry.py`.

## Record and replay (`reliability/recording.py`, #13, REQ-M-03)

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

## Fault injection (`reliability/faults.py`, #14, REQ-M-07)

Injects the failure scenarios on purpose, so the baseline and every fix are measured under the
same faults. HTTP faults are injected in the HTTP clients (`requests.Session.send`,
`httpx.Client.send`, `httpx.AsyncClient.send`), so the code under test is not changed. They sit
above the recording layer: the same configuration works in live, record and replay mode, and an
injected fault is never written to a recording. `worker.py` runs the worker inside both.

| Fault | Scenario | What happens |
|---|---|---|
| `http_500`, `http_502`, `http_503`, `http_429` | S2, S7 | Error answer without calling the service (`429` with `Retry-After`). |
| `timeout`, `connection_error` | S2, S7 | The HTTP client's own exception is raised, without waiting. |
| `empty_result` | S3 | Real answer, but JSON lists emptied and Atom `<entry>` elements removed. |
| `truncated_body` | S3 | Real answer cut off (`fraction` kept). |
| `llm_truncated_json`, `llm_wrong_schema` | S4 | The LLM's message content cut in half, or replaced by JSON of the wrong shape. |
| `placeholder_pdf` | S6 | A downloaded PDF replaced by placeholder content. |
| worker crash (`scripts/crash_worker.py`) | S1 | The worker is killed with SIGKILL mid-run and restarted. |

`DIAOS_FAULTS` names a configuration (YAML or JSON file, or inline JSON); not set means no
faults. Each rule picks a fault, the hosts and path it applies to, a `rate`, and optionally
`after` (skip the first matches) and `max`. One file per scenario is in `temporal-worker/faults/`.

```bash
cd temporal-worker
DIAOS_HTTP_MODE=replay DIAOS_RECORDING=~/diaos-recordings/pilot.yaml \
  DIAOS_FAULTS=faults/S7-all-sources-down.yaml DIAOS_FAULT_LOG=~/diaos-runs/s7.jsonl uv run worker
# S1, combinable with the above
uv run python scripts/crash_worker.py --after 20 --times 2 -- uv run worker
```

- **Reproducible.** Whether a request gets a fault is decided by a hash of the `seed`, the rule
  and the request (method, URL, body, and how often it was seen before), not by call order. Two
  runs with the same seed and the same requests get the same faults, also with concurrent calls.
- **Audited.** Every injected fault (and every S1 crash) is logged as a warning and appended to
  `DIAOS_FAULT_LOG` (JSONL: time, scenario, fault, request). The evaluation (#26) reads it to
  check that a fault run got the faults it was meant to.
- **Not covered here:** S5 (the model wrongly reports a match) is a property of the verifier and
  is measured on the test set, not injected. S8 (overload) and S9 (cached failures) need the
  verifier's parallel runs and cache, and come with #30 and #19.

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

`tests/unit/test_recording.py` and `tests/unit/test_faults.py` cover record and replay and fault
injection against a local HTTP server, so they need no network. There are no workflow-level tests
(Temporal test environment) yet.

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
