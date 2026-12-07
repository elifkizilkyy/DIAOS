# Software Requirements Specification: Reliable Citation Verification

| | |
|---|---|
| Project | DIAOS, lab "Building Large Language Model Applications", WS 26/27, Chair i5 / DBIS, RWTH Aachen |
| Team | Elif, Dellwyn |
| Supervisor | Jin Er, M.Sc. |
| Version | 1.0 (SRS v1, issue #1) |
| Basis | Proposal v2, approved by Jin (Nov 2026); kick-off with Jin (26 Oct 2026, see wiki) |
| Status | Draft for review |

Issues, commits, tests and the failure log reference the IDs in this document (`REQ-F-05`, `S3`,
...). IDs are never reused or renumbered; a dropped requirement is marked *withdrawn*. Change this
file only by PR, approved by the other team member. Agree significant scope changes with Jin first.

## 1. Introduction

### 1.1 Purpose

This document specifies what the citation verifier must do and how its reliability is measured.
It is the reference for implementation, testing, evaluation and the presentations.

### 1.2 Scope

DIAOS is a research agent built on Temporal. This semester we make **one** workflow reliable end
to end: a **citation verifier** that takes a paper, checks every reference against public
scholarly sources, checks whether the cited paper supports the claim, and reports evidence-backed
verdicts. It replaces the simulated citation analysis in the current code.

Reliability is **demonstrated by measurement**, not claimed: the current code (baseline) and our
version are both run on a labelled test set, with and without injected faults. Silent failures (a
run that looks successful but gives a wrong or incomplete answer) are the central concern.

**Out of scope**

- The broader research-assistant vision (source discovery, access to course materials, thesis
  topic suggestions). It may motivate future work but is not built or evaluated this semester.
- Sources other than arXiv, OpenAlex, Crossref and DBLP (e.g. Semantic Scholar).
- Fixing the existing `ResearchWorkflow` beyond what is needed to run the baseline. It stays as
  the "before" system.
- Building a new UI. The existing Next.js client is reused to display results (REQ-I-06).
- Automatic access to paywalled papers (see REQ-C-01).
- Multi-user operation, authentication and production deployment.

### 1.3 Definitions

| Term | Meaning |
|---|---|
| Reference | One entry in a paper's reference list. |
| Citing sentence | A sentence in the paper's body that cites a reference. |
| Source | One of the four external services queried: arXiv, OpenAlex, Crossref, DBLP. |
| Source record | The metadata a source returns for a candidate match (title, authors, year, IDs). |
| Deterministic match | A match decided by code, not by the LLM: equal DOI or arXiv ID, otherwise title, authors and year within fixed, documented thresholds (REQ-F-05). |
| Existence verdict | `verified`, `metadata_mismatch`, `not_found` or `could_not_verify` (REQ-F-04). |
| Claim-support verdict | `supported`, `not_supported` or `cannot_tell` (REQ-F-07). |
| Overrule | A case where the deterministic check disagrees with the LLM and the deterministic result is kept (REQ-F-06). |
| Silent failure | A run that finishes and looks successful but whose output is wrong, incomplete or fabricated. |
| Run | One execution of the verifier on one paper. A batch is several runs (REQ-F-09). |
| Clean run | A run on recorded responses with no injected fault; the reference answer for fault runs. |
| Fault run | A run with one or more failure scenarios (S1–S9) injected on purpose. |
| Baseline | The current code measured on the test set, clean and with faults, before any fix. |
| Record and replay | External responses are recorded once and replayed, so runs are repeatable (REQ-M-03). |

### 1.4 References

- `docs/architecture.md`: the current code and, as it lands, the verifier design.
- `docs/failure-log.md`: every observed failure (REQ-M-08).
- Wiki: kick-off notes with Jin (26 Oct 2026) and team meeting notes.
- Jin's email of 2 Dec 2026 on paywalled full texts (reflected in REQ-C-01 to REQ-C-03).

### 1.5 Conventions

- **Priority:** **M** must (needed to pass the milestone it belongs to), **S** should (planned,
  may be cut with Jin's agreement), **C** could (only if time remains).
- **Verification:** **T** automated test, **Me** measurement in an evaluation run, **I**
  inspection or review, **D** demonstration.
- **Proposed** targets are a first suggestion for review. **After baseline** means the target is
  set once the baseline numbers exist (milestone 1), so it is realistic and comparable.

## 2. Overall description

### 2.1 Product perspective

The verifier is a new, fixed-order Temporal workflow inside the existing Python worker, next to
the inherited `ResearchWorkflow`. Temporal provides durable execution (retries, timeouts, resume
after a worker crash) and the Temporal UI shows every run's history. External sources and the
LLM are called only from activities. See `docs/architecture.md` for the current structure.

### 2.2 Users and stakeholders

| Who | Interest |
|---|---|
| Student or researcher (end user) | Find broken or unsupported citations in a paper, with evidence. |
| Team (Elif, Dellwyn) | Build, measure and explain the system. |
| Supervisor (Jin) | A white-box, reliable, cheap, transparent and useful process, with comparable results and honest negative results (kick-off, 26 Oct). |

### 2.3 Operating environment

- Local stack via `docker-compose`: Temporal server, PostgreSQL, Temporal UI; Python worker.
- Python managed with `uv`; CI on GitHub Actions (lint and unit tests, no network or API keys).
- LLM via the OpenAI API, as in the current activities.

### 2.4 Design constraints

| ID | Constraint |
|---|---|
| REQ-C-01 | Paywalled full texts (test set only) are downloaded **by hand** through RWTH network/VPN. The system never downloads paywalled papers automatically or in bulk. |
| REQ-C-02 | Paywalled papers stay outside the repository and are never shared. If RWTH lacks access, swap the paper. |
| REQ-C-03 | Live runs use open-access papers only. |
| REQ-C-04 | Python via `uv`. Every PR is approved by the other team member before merging. |
| REQ-C-05 | Use existing tools where possible (Temporal, existing source APIs and libraries) and justify each choice in the presentations, ideally against an alternative. |

### 2.5 Assumptions and dependencies

- The four sources' public APIs stay available for free at research volumes; their limits and
  terms are documented per source in #15.
- OpenAI API access is available for the whole semester within an affordable budget.
- RWTH library access covers most paywalled papers in the test set (otherwise REQ-C-02 applies).
- Temporal's retry, timeout and history semantics behave as documented; we test our use of them,
  not Temporal itself.

## 3. Specific requirements

### 3.1 External interfaces

| ID | Requirement | Prio | Verif. |
|---|---|---|---|
| REQ-I-01 | **Input:** a run starts from one open-access paper, given as a PDF file or an arXiv ID. It can be started with a single command or script; a UI is not required. *Proposed, to confirm in #21/#27.* | M | D |
| REQ-I-02 | **Output:** one machine-readable report (JSON) per run with run status, the sources that failed, and per reference both verdicts with evidence (REQ-F-08); plus a short human-readable summary. *Format proposed, to confirm in #25.* | M | T, I |
| REQ-I-03 | **Sources:** each source client documents its endpoint, rate limits, terms of use and error types, and follows the provider's usage rules (e.g. identifying itself where asked). | M | I |
| REQ-I-04 | **LLM:** every result records the model name and version used, so runs stay comparable. | M | I |
| REQ-I-05 | **Temporal:** the verifier is registered on the worker and every run, activity and retry is visible in the Temporal UI. | M | D |
| REQ-I-06 | **Display:** the report of a run (REQ-I-02), including both verdicts and their evidence per reference, can be viewed in the existing Next.js client. | S | D |

### 3.2 Functional requirements

| ID | Requirement | Prio | Verif. |
|---|---|---|---|
| REQ-F-01 | Fixed-order Temporal workflow, one activity per reference, so that faulty and clean runs are directly comparable. No LLM-chosen control flow. | M | I, T |
| REQ-F-02 | Extract the reference list and the citing sentences from a paper. | M | T, Me |
| REQ-F-03 | Existence check of each reference against arXiv, OpenAlex, Crossref and DBLP. | M | T |
| REQ-F-04 | Existence verdict ∈ `verified`, `metadata_mismatch`, `not_found`, `could_not_verify`. `could_not_verify` (sources failed or unreachable) is never reported as `not_found`. | M | T, Me |
| REQ-F-05 | `verified` requires a **deterministic match**: equal DOI or arXiv ID; otherwise title, authors and year within fixed thresholds, documented in `docs/architecture.md`. The LLM's judgement alone never yields `verified`. | M | T |
| REQ-F-06 | Record every case where the deterministic check overrules the model. | M | T |
| REQ-F-07 | Claim support for each verified reference: does the cited paper support the citing sentence? Verdict ∈ `supported`, `not_supported`, `cannot_tell` (e.g. only the abstract was available). | M | Me |
| REQ-F-08 | Report both verdicts per reference with the retrieved source record and the passage behind each verdict. No verdict without evidence. | M | T |
| REQ-F-09 | Batch mode: papers run in parallel as child workflows, sharing a cache and per-source rate limits. | S | D, Me |
| REQ-F-10 | Fair scheduling across sources: one slow or rate-limited source must not block the others. | S | Me |
| REQ-F-11 | Failed or partial lookups are never cached as valid results. | M | T |

### 3.3 Reliability requirements

Each requirement is measured on the test set (REQ-M-01) in fault runs against the clean run,
for the baseline and for our version (REQ-M-07).

| ID | Requirement | Target | Scen. | Prio | Verif. |
|---|---|---|---|---|---|
| REQ-R-01 | After a worker crash mid-run, the run resumes and finishes without redoing completed activities. | 100 % of crashed runs finish. *Proposed.* | S1 | M | Me |
| REQ-R-02 | No reference is processed twice to completion within a run, including after retries and crash resume. | 0 duplicates. *Proposed.* | S1, S2 | M | Me, T |
| REQ-R-03 | Transient API errors, timeouts and rate-limit responses within the retry budget do not change the result. | Verdicts equal to the clean run for 100 % of references. *Proposed.* | S2 | M | Me |
| REQ-R-04 | When a source stays unavailable beyond the retry budget, the run still finishes, names the failed sources, and affected references are `could_not_verify`. | 0 references wrongly `not_found`. *Proposed.* | S3, S7 | M | Me, T |
| REQ-R-05 | No silent success: a run with a permanently failed step is reported as failed or partial, never as a fully successful run. | 0 silent successes. *Proposed.* | S1, S2, S4 | M | Me, T |
| REQ-R-06 | Malformed LLM output is detected; it is retried or the reference is marked, and never turned into a verdict. | 0 verdicts from unparsed output. *Proposed.* | S4 | M | T, Me |
| REQ-R-07 | Wrong LLM matches or claim-support judgements are limited and visible. | Precision, recall and false-flag rate: *after baseline*. Overrules always logged (REQ-F-06). | S5 | M | Me |
| REQ-R-08 | No placeholder or fabricated data reaches a report; corrupted downloads are detected. | 0 occurrences. *Proposed.* | S6 | M | T, Me |
| REQ-R-09 | Under parallel load with simulated rate limits, all runs finish and a slow source does not stall the others. | Throughput and finish rate: *after baseline*. | S8 | S | Me |
| REQ-R-10 | Failed or partial lookups are never served from the cache. | 0 cache hits on failed lookups. *Proposed.* | S9 | M | T, Me |

### 3.4 Quality requirements

| ID | Requirement | Prio | Verif. |
|---|---|---|---|
| REQ-Q-01 | **Transparency:** for any verdict, the activities, source calls and LLM calls behind it can be followed in the Temporal UI and in the report, without reading the code. | M | D |
| REQ-Q-02 | **Cost:** LLM tokens and API calls are recorded per paper (REQ-M-06), and a configurable LLM budget per paper is enforced; a paper that hits the limit is reported as partial, not as failed silently. | S | T, Me |
| REQ-Q-03 | **Ease of use:** a user can verify a paper with one command and read the result without looking at logs. | S | D |
| REQ-Q-04 | **Maintainability:** adding a source means adding one activity and registering it; no change to LLM prompts or the old tool registry. | S | I |
| REQ-Q-05 | **Secrets:** API keys come only from the environment or a local `.env`, are never committed, and CI runs without them. | M | I |
| REQ-Q-06 | **Reproducibility:** an evaluation run can be repeated from its recordings with the same configuration and model version, and gives the same verdicts. | M | Me |

### 3.5 Failure scenarios

Referenced as `S1`–`S9` in issues, commits, tests and the failure log. Every scenario must be
**injectable on purpose** (#14) and measured on the baseline and on our version.

| ID | Scenario | Silent? | Owner | Reliability req. |
|---|---|---|---|---|
| S1 | Worker crash mid-run | no | Elif | REQ-R-01, R-02, R-05 |
| S2 | API errors, timeouts, rate limits | no | Elif | REQ-R-02, R-03, R-05 |
| S3 | Partial or empty results from a source | yes | Dellwyn | REQ-R-04 |
| S4 | Malformed LLM output | yes | Dellwyn | REQ-R-05, R-06 |
| S5 | Model wrongly reports a match or claim support (**central**) | yes | Dellwyn | REQ-R-07 |
| S6 | Placeholder or corrupted data (e.g. the arXiv fallback's fake PDF) | yes | Elif | REQ-R-08 |
| S7 | All sources unavailable | yes | Elif | REQ-R-04 |
| S8 | Overload in parallel runs (rate limits exhausted, one slow source blocking others) | yes | Elif | REQ-R-09 |
| S9 | A failed or partial lookup cached and reused for later papers | yes | Elif | REQ-R-10 |

"Silent" means the scenario can produce a wrong result that still looks successful. S1 and S2
are loud by nature (a crash or an error), but they can turn silent if errors are swallowed, which
the current code does (see `docs/architecture.md`).

### 3.6 Measurement

| ID | Requirement |
|---|---|
| REQ-M-01 | Test set of 30–50 papers with labelled references: real citation errors from published papers; references we break on purpose (non-existent papers, wrong authors or years); correct but hard-to-match references (preprint vs. published, title or author-name variants). |
| REQ-M-02 | A subset of citing sentences labelled for claim support. |
| REQ-M-03 | Record and replay: API responses recorded once and replayed, so faulty and clean runs share one baseline. Load tests run live and on the replay with simulated rate limits. |
| REQ-M-04 | Correctness metrics: precision and recall for erroneous references and for claim support; false-flag rate on correct references; deterministic-check overrule rate. |
| REQ-M-05 | Reliability metrics: share of runs that finish; agreement with the clean run; references processed twice. |
| REQ-M-06 | Load metrics: throughput (papers/hour), cost per paper (API calls, LLM tokens), cache hit rate. |
| REQ-M-07 | All metrics reported with and without injected faults. |
| REQ-M-08 | Every failure logged in [failure-log.md](failure-log.md) with symptom, root cause, fix and measurement. |

## 4. Traceability

Requirement and scenario links as stated in each issue. Keep this table in sync when issues are
added or re-scoped.

| Issue | Task | Requirements | Scenarios |
|---|---|---|---|
| #8 | Activities swallow exceptions | REQ-M-05 | S2 |
| #9 | LLM failure ends the loop as success | REQ-M-05 | S4 |
| #10 | Workflow catch-all marks failed runs COMPLETED | REQ-M-05 | S1, S2 |
| #11 | Activities without a retry policy | REQ-M-05 | S2, S7 |
| #12 | Failure log format and location | REQ-M-08 | |
| #13 | Record and replay | REQ-M-03, REQ-Q-06 | |
| #14 | Fault injection framework | REQ-M-07 | S1–S4, S6–S9 |
| #15 | Source clients | REQ-F-03, REQ-I-03 | S2, S3 |
| #16 | Source fallback, all sources down | REQ-F-04, REQ-R-04 | S2, S7 |
| #17 | Placeholder data, corrupted downloads | REQ-F-08, REQ-R-08 | S6 |
| #18 | Crash resume, idempotent activities | REQ-M-05, REQ-R-01, REQ-R-02 | S1 |
| #19 | Lookup cache | REQ-F-11, REQ-R-10 | S9 |
| #20 | Test set design, labelling guide | REQ-M-01, REQ-M-02, REQ-C-01 | S3, S5 |
| #21 | Reference and citing-sentence extraction | REQ-F-02, REQ-I-01 | S3, S4 |
| #22 | Deterministic match, overrule log | REQ-F-05, REQ-F-06 | S5 |
| #23 | Existence verdict logic | REQ-F-04 | S3, S5, S7 |
| #24 | Claim support | REQ-F-07, REQ-M-02, REQ-C-01, REQ-C-03 | S4, S5 |
| #25 | Report with evidence | REQ-F-08, REQ-I-02 | S5 |
| #26 | Evaluation script | REQ-M-04, REQ-M-05, REQ-M-07 | |
| #27 | Verifier workflow skeleton | REQ-F-01, REQ-I-05 | |
| #28 | Label the test set | REQ-M-01, REQ-M-02, REQ-C-01, REQ-C-02 | |
| #29 | Baseline run | REQ-M-05, REQ-M-07, REQ-M-08 | S1, S9 |
| #30 | Batch mode | REQ-F-09 | S1, S8 |
| #31 | Rate limiting, fair scheduling | REQ-F-10, REQ-R-09 | S8 |
| #32 | Load metrics | REQ-M-06, REQ-Q-02 | S8 |

Not yet covered by an issue: REQ-I-04, REQ-I-06, REQ-R-05, REQ-R-06, REQ-Q-01, REQ-Q-03, REQ-Q-04,
REQ-Q-05. Each needs an issue or a home in an existing one.

## 5. Milestones and ownership

| Milestone | Due | Content |
|---|---|---|
| Setup | 08.12.2026 | SRS v1 (#1), CI (#3), GitHub Project (#33) |
| M1 Baseline | 18.12.2026 | Run the **current** code with injected faults, before any fix. This is the "before" number in the final presentation. |
| Midterm slide draft to Jin | 30.12.2026 | Baseline numbers and verifier design |
| M2 Verifier | 08.01.2027 | Existence verdicts with the deterministic match check, plus record and replay |
| Midterm presentation | 13.01.2027 | |
| M3 Claim support | 29.01.2027 | Claim support, then the full test set |
| M4 Load and faults | 08.02.2027 | Batch mode, load and fault runs |
| Final slide draft to Jin | 10.02.2027 | |
| M5 Final presentation | 24.02.2027 | Final measurement and presentation |
| Technical report | 05.03.2027 | |
| Individual oral exam | 09.03.2027 | |

**Ownership**

- **Elif**: retrieval, fault handling and load. Sources, retries, fallbacks, crash resume, record
  and replay, parallel runs, shared cache, rate limiting, fair scheduling, throughput and cost
  (S1, S2, S6–S9).
- **Dellwyn**: extraction, matching, claim support and evaluation. Verdict logic, the deterministic
  match check, test set design and metrics (S3–S5).
- **Shared**: test-set labelling, baseline run, integration, failure log, presentations, mutual
  review of PRs and results.

## 6. Open decisions

| Topic | Decide in | Note |
|---|---|---|
| Input format (PDF, arXiv ID, DOI) | #21, #27 | REQ-I-01 proposes PDF or arXiv ID. |
| Report format | #25 | REQ-I-02 proposes JSON plus a short summary. |
| Match thresholds | #22 | Fixed before the baseline is compared with our version. |
| Proposed reliability targets | review of this PR | REQ-R-01 to R-06, R-08, R-10. |
| Targets set after baseline | after M1 | REQ-R-07, REQ-R-09. |
| arXiv MCP subprocess under record and replay | #13 | Its calls happen outside the worker process and cannot be recorded directly. |
| Failure log location | #12 | `docs/failure-log.md` exists; #12 leans towards GitHub issues. |
