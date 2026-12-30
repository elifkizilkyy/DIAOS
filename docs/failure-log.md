# Failure Log

One entry per observed failure (REQ-M-08). Add the newest entry at the top. Fill in "Fix" and
"After" once they exist. Keep the "Before" numbers even after a fix: they are the baseline.

## Template

```markdown
### F-NNN: <short title>
- **Scenario:** S<n>
- **Date / found by:** YYYY-MM-DD, <name>
- **Symptom:** what we observed (include whether the run looked successful)
- **How to reproduce:** fault injected, input, command
- **Root cause:** file/function and why
- **Fix:** PR #, what changed
- **Measurement:** metric before → after (same replay baseline)
```

## Entries

### Baseline: research-workflow bugs (2026-12-05)

Measured with [`scripts/baseline_research_workflow.py`](../temporal-worker/scripts/baseline_research_workflow.py):
the real `ResearchWorkflow` and activities on Temporal's test server, with OpenAI replaced by a
scripted fake and one injected fault per case. No API key, no network. Run on `main` (d1cbb46) and on
the PR branches #37 (c6f7d2e), #38 (3710416), #41 (614f6a0); each branch includes the ones before it.

| Case (injected fault) | main | #37 | #38 | #41 |
|---|---|---|---|---|
| clean (none) | ok | ok | ok | ok |
| `arxiv_down`: arXiv search raises on every call | **silent** | hidden | hidden | FAILED |
| `planning_llm_down`: OpenAI times out (planning) | **silent** | hidden | hidden | FAILED |
| `next_action_llm_down`: OpenAI times out (next action) | **silent** | hidden | hidden | FAILED |
| `next_action_wrong_shape`: `use_tool` without `tool_args` | **silent** | **silent** | hidden | FAILED |
| `summary_llm_down`: OpenAI times out (summary) | **silent** | hidden | hidden | FAILED |
| `tool_list_down`: `get_available_tools` raises | never ends | never ends | never ends | FAILED |

**silent** = COMPLETED with `success: True` (looks like a normal result). **hidden** = COMPLETED
with `success: False` (only visible by reading the result payload). **never ends** = still retrying
when the 2 h test limit stopped it; the client sets no workflow timeout, so in real use it runs forever.

Silent or never-ending runs out of 6 fault cases: main 6/6, #37 2/6, #38 1/6, #41 0/6.
Runs Temporal shows as FAILED: main 0/6, #37 0/6, #38 0/6, #41 6/6.

### F-010: DBLP turns away every automated API request
- **Scenario:** S7 (a source unavailable), in reality rather than injected
- **Date / found by:** 2026-12-29, Elif (live test of the DBLP client, #15)
- **Symptom:** `https://dblp.org/search/publ/api?...&format=json` answers HTTP 202 with an HTML page
  "Making sure you're not a bot!" (Anubis bot protection) instead of JSON. The same on both
  official mirrors (dblp.uni-trier.de, dblp.dagstuhl.de) and with any User-Agent.
- **How to reproduce:** `curl -s -o /dev/null -w "%{http_code} %{content_type}" "https://dblp.org/search/publ/api?q=attention&format=json"`
- **Root cause:** DBLP put its whole site, the API included, behind Anubis, which requires a
  browser to solve a JavaScript proof of work. An API client cannot, and must not try to.
- **Fix:** the client recognises a bot-protection page and raises the non-retryable error type
  `blocked` instead of `bad_response` (which would be retried in vain); the reference then gets
  `could_not_verify` from DBLP, never `not_found`. DBLP itself stays unavailable: options are
  continuing with Crossref, OpenAlex and arXiv, asking the DBLP team for API access, or querying
  DBLP's open data dump locally.
- **Measurement:** DBLP requests answered with data: 0 of 6 (3 addresses x 2 User-Agents).

### F-009: A tool's error result counts as a successful activity
- **Scenario:** S6 (paper not available); the same pattern as F-001, for errors that are returned
  instead of raised
- **Date / found by:** 2026-12-17, Elif (live run `first-run-2`, RWTH KI:connect, `gpt-oss-120b`)
- **Symptom:** `arxiv_read_paper` returned `{"success": false, "error": "Paper 2406.14891 not found
  locally"}`, and `dynamic_tool_activity` completed with `"success": true` around it. Temporal saw a
  successful activity, so nothing was retried or reported; only the LLM noticed and switched to
  `process_pdf`. A run where the LLM does not notice would continue as if the paper had been read.
- **How to reproduce:** live run, query "retrieval-augmented generation for question answering";
  the LLM chooses `arxiv_download_paper` and then `arxiv_read_paper` (Temporal history of
  `first-run-2`, events 58-89).
- **Root cause:** #37 made tools that *raise* fail the activity. The arXiv tools in
  `src/tools/arxiv_client_mcp.py` (`arxiv_read_paper`, `arxiv_download_paper`, others) still *return*
  `{"success": false, ...}`, and `dynamic_tool_activity` does not look at the tool's `success` field.
- **Fix:** open
- **Measurement:** activities completed as successful although the tool failed, in `first-run-2`: 1
  (`arxiv_read_paper`)

### F-008: arXiv download reports success without a file
- **Scenario:** S6
- **Date / found by:** 2026-12-17, Elif (live run `first-run-2`, RWTH KI:connect, `gpt-oss-120b`)
- **Symptom:** `arxiv_download_paper` for 2406.14891 returned `"success": true, "status": "downloaded"`
  with `local_path`, `file_size` and `metadata_path` all `null`, after under a second. No file existed:
  the next step, `arxiv_read_paper`, found nothing (F-009). The run looked successful.
- **How to reproduce:** as F-009 (Temporal history of `first-run-2`, events 58-60).
- **Root cause:** in `arxiv_download_paper` (`src/tools/arxiv_client_mcp.py`), the MCP branch returns
  `"success": True` no matter what the MCP server answered, and fills a missing status with
  `"downloaded"`. Why the server's answer had no file is not confirmed yet; likely it reports a
  conversion still in progress, or stores the paper under a different name than the `<id>.pdf` that
  `arxiv_read_paper` looks for. (Without MCP, the same function writes a fake PDF instead; the known
  S6 problem from `CLAUDE.md`.)
- **Fix:** open
- **Measurement:** downloads reported as successful without a file, in `first-run-2`: 1 of 1

### F-007: LLM answer cut off at the token limit, retried in vain
- **Scenario:** S4
- **Date / found by:** 2026-12-16, Elif (first live run with RWTH KI:connect, `gpt-oss-120b`)
- **Symptom:** `llm_plan_research` failed three times with `JSONDecodeError: Unterminated string`, each
  time around character 6000. The run failed visibly (thanks to #37 and #41), but all three attempts
  were wasted: the same prompt gives the same long answer.
- **How to reproduce:** live run with `LLM_MODEL=gpt-oss-120b`, query "retrieval-augmented
  generation for question answering".
- **Root cause:** `max_tokens=1500` (plan), 800 (next action), 2000 (summary) were sized for
  `gpt-4.1-mini`; `gpt-oss-120b` writes longer plans. The code never checked `finish_reason`, so a
  cut-off answer only surfaced as a JSON error, which is retried.
- **Fix:** PR for #47: one ceiling of 16000 tokens for every LLM answer (a ceiling costs nothing
  unless used); an answer with `finish_reason == "length"` raises a non-retryable `LLMAnswerCutOff`
  error that names the limit and the model.
- **Measurement:** attempts on a cut-off plan: 3 (retried JSON error) → 1 (non-retryable, clear reason).
  Raising the limits one at a time did not hold: live run `first-run-2` (2026-12-17) was cut off in
  the summary at 4000 tokens, and `first-run-3` in the next action at 2000, once the context held a
  full paper. Both failed after 1 attempt with `LLMAnswerCutOff`, so the check works. The reason is
  that gpt-oss-120b's reasoning counts against the limit, so the limit is now one generous ceiling.

### F-006: Discovered papers are never counted
- **Scenario:** none of S1–S9; a wrong result on every run, including clean ones
- **Date / found by:** 2026-12-05, Dellwyn (baseline script)
- **Symptom:** in the clean case the search returns one paper, but `papers_discovered` is 0 and the
  paper never reaches the research context or the summary. The run looks successful.
- **How to reproduce:** `clean` case of the baseline script; see the `papers_discovered` column.
- **Root cause:** `dynamic_tool_activity` wraps the tool output as `{"success", "tool_name", "result", ...}`,
  but `ResearchWorkflow._update_context_with_results` looks for `"papers"` at the top level.
- **Fix:** open (no issue yet)
- **Measurement:** `papers_discovered` in the clean case: 0 on main, #37, #38 and #41 (expected 1)

### F-005: Activities without a retry policy retry forever
- **Scenario:** S2
- **Date / found by:** 2026-12-05, Dellwyn (baseline script)
- **Symptom:** when `get_available_tools` fails every time, the run never ends. It was still retrying
  when the 2 h test limit stopped it, which made the activity fail and the run COMPLETE with `success: False`.
- **How to reproduce:** `tool_list_down` case.
- **Root cause:** `get_available_tools`, `validate_tool_usage` (and, before #37, the summary call) set no
  `retry_policy`; Temporal's default is unlimited attempts. The client sets no workflow timeout.
- **Fix:** PR #41 (#11): one shared `BOUNDED_RETRY_POLICY` (3 attempts) on every activity call.
- **Measurement:** main, #37, #38: 78 attempts over 119 min (test time), no end → #41: 3 attempts, FAILED.

### F-004: Failed runs are marked COMPLETED
- **Scenario:** S1, S2
- **Date / found by:** 2026-12-05, Dellwyn (baseline script)
- **Symptom:** once activities raise (#37), every fault case still ends as COMPLETED with
  `success: False`. The Temporal UI shows no failed runs, and the client has to read the payload.
- **How to reproduce:** any fault case on #37 or #38.
- **Root cause:** `ResearchWorkflow.run` wraps its body in `try/except Exception` and returns `success: False`.
- **Fix:** PR #41 (#10): catch-all removed, so the error fails the workflow. The client poll route and
  activity monitor show the failure reason.
- **Measurement:** fault cases shown as FAILED: 0/6 on main, #37, #38 → 6/6 on #41.

### F-003: Wrongly shaped LLM answer wastes every iteration
- **Scenario:** S4
- **Date / found by:** 2026-12-05, Dellwyn (baseline script)
- **Symptom:** the LLM answers `use_tool` without `tool_args`. All 10 iterations are skipped without
  any tool call, and the run COMPLETES with `success: True` and a summary of nothing.
- **How to reproduce:** `next_action_wrong_shape` case.
- **Root cause:** the workflow checked `if "tool_name" in next_action and "tool_args" in next_action`
  and silently moved to the next iteration otherwise; `llm_analyze` never validated the shape.
- **Fix:** PR #38 (#9): `llm_analyze` validates the answer with a pydantic schema and raises, so Temporal retries.
- **Measurement:** main and #37: 10 next-action calls, 0 tool calls, silent → #38: 2 attempts, hidden →
  #41: 3 attempts, FAILED.

### F-002: LLM failures end the run as a success
- **Scenario:** S4
- **Date / found by:** 2026-12-05, Dellwyn (baseline script)
- **Symptom:** OpenAI timing out in planning, next-action or summary calls still gives COMPLETED with
  `success: True`. A next-action failure ends the loop after one call ("complete"); a planning failure
  continues on a fallback plan; a summary failure returns an error dict as the summary.
- **How to reproduce:** `planning_llm_down`, `next_action_llm_down`, `summary_llm_down` cases.
- **Root cause:** `llm_plan_research`, `llm_analyze` and `_generate_research_summary` catch every
  exception and return a fallback (`llm_activities.py`).
- **Fix:** PR #37 (#8): exceptions propagate; PR #41 makes them fail the run.
- **Measurement:** attempts (planning / next action / summary) and outcome: main 1 / 1 / 1, silent →
  #37: 3 / 2 / 3, hidden → #41: 3 / 3 / 3, FAILED.

### F-001: Tool errors are swallowed, so retries never fire
- **Scenario:** S2
- **Date / found by:** 2026-12-05, Dellwyn (baseline script)
- **Symptom:** with arXiv unreachable, the search is attempted once, the LLM moves on, and the run
  COMPLETES with `success: True`.
- **How to reproduce:** `arxiv_down` case.
- **Root cause:** `arxiv_search_papers` and `dynamic_tool_activity` catch every exception and return
  `{"success": False, ...}`, so Temporal never sees a failure.
- **Fix:** PR #37 (#8): the catch-alls are removed; PR #41 makes the final error fail the run.
- **Measurement:** arXiv attempts and outcome: main 1, silent → #37: 2, hidden → #41: 3, FAILED.
