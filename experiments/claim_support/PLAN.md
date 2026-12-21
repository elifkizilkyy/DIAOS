# Plan: claim-support experiments (#24)

## Context
Extraction (#21) gives each reference and the sentences that cite it. #24 asks whether the cited
paper supports what the citation says (REQ-F-07), with the passage as evidence (REQ-F-08). S5 (a
wrong "supported") is the central risk. We try approaches in `experiments/claim_support/`,
measure each step separately, and only then move the winner into `temporal-worker/src/`.

Research is in `research_notes/Claim verification pipeline improvements/`. Two papers set the
method:
- **RefVerifier** (arXiv 2609.07652) evaluates evidence retrieval with hit@3, MRR and R@3 against
  annotated spans, and runs an oracle ablation: verdicts with gold evidence vs. retrieved evidence
  (0.72 vs. 0.59 accuracy).
- **CNCV** (arXiv 2608.30145) crosses claim type (raw, LLM-normalised, human-normalised) with
  evidence type (abstract; BM25 plus cross-encoder; an LLM retriever, each with raw or normalised
  query; gold evidence) for 18 classifiers.
  - Evidence type drives the verdict about 4–11× more than claim type.
  - Normalisation helps mostly **as the retrieval query**: macro recall goes from 38% to 45% with
    BM25 plus cross-encoder, and from 50% to 64% with the LLM retriever.
  - As the judge's input it made no significant difference for LLM judges.
  - Only the LLM retriever with the normalised claim reached gold-evidence quality.
  - Best zero-shot LLM: 0.69 macro-F1. Fine-tuned encoders: 0.56.

## Answers to your three points
1. **Is step 1 needed?** Probably only as the retrieval query; the judge can likely read the
   citing sentence verbatim. We measure both rather than assume: raw vs. normalised claim, crossed
   with every retriever, as in CNCV.
2. **Retrieval.** BM25 plus dense plus a reranker is the baseline. The LLM retriever is the
   candidate to beat it: one call reads the claim and all sentences of the cited paper and returns
   up to 10. Its output is grounded back to source sentences by exact, then substring, then lexical
   matching. We measure retrieval separately against gold evidence, as both papers do.
3. **Judge = LLM.** Zero-shot models on KI:connect first, then a QLoRA fine-tune of a small Qwen3
   on **human-labelled** data. SemanticCite trained on GPT-4.1 labels; we use CNCV and
   Citation-Integrity instead.

## Data
"Gold evidence" means the sentences of the cited paper that human annotators marked as supporting
or refuting the citation. Retrieval is scored against them, and the oracle ablation feeds them to
the judge directly.

| Set | Size, domain | Gives us | Use |
|---|---|---|---|
| **CNCV** (github IntelligentBibliometrics/CNCV, no licence file: research use, cite) | 1,444 citations, information science; train 1,154, dev 146, test 144 | Raw claim, human-normalised claim, gold evidence sentence ids, 6- and 3-class labels, the sentence-split cited text | Main dev and test for all three steps; training data |
| **Citation-Integrity** (github ScienceNLP-Lab/Citation-Integrity, MIT) | 3,063 citations to 100 biomedical papers | Labels ACCURATE / NOT_ACCURATE / IRRELEVANT, gold evidence in full text | Second domain; training data |
| **Ours** (test-set papers) | About 100 citations from arXiv and PMC papers, cited paper open access (REQ-C-03) | Our extraction's real output, CS/ML domain | Out-of-domain test, never trained on |
| **Ours, synthetic** | Each of our citations paired with a *different* reference of the same paper | Free `not_supported` labels | False-accept rate (S5) at scale |

- **Labels.** Our verdicts stay `supported` / `not_supported` / `cannot_tell` (REQ-F-07).
  - CNCV maps as follows: Accurate → `supported`; Major error → `not_supported`.
  - Partially supported is scored twice, lenient (→ `supported`) and strict (→ `not_supported`),
    as RefVerifier does.
  - `cannot_tell` is set by code when only the abstract or no full text is available. It is never
    an LLM label, and missing text is never `not_supported` (RefVerifier's paywall bug).
- **Our own labels.** Each of us labels the same 30 citations independently, and we report
  Cohen's κ. The rest is split between us. Each label comes with the gold evidence sentence ids.
  This covers REQ-M-02 and feeds #20 and #28.

## Pipeline variants (the factors)
- **Claim** (C):
  - `raw`: the citing sentence verbatim;
  - `auto-sentence`: LLM-normalised from the citing sentence alone (scope to the marker,
    perspective, one proposition sentence, as in CNCV);
  - `auto-paragraph`: the same, but the LLM also reads the citing paragraph as context. The
    paragraph never becomes the claim itself, because it holds claims about other papers too.
    Citation-Integrity and our own set only: CNCV has no citing paragraphs and doesn't name the
    citing papers;
  - `gold`: CNCV's human version, CNCV only.
- **Evidence** (E):
  - `abstract`;
  - `hybrid-raw` / `hybrid-norm`: BM25 plus dense (Qwen3-Embedding-0.6B), fused, reranked by
    Qwen3-Reranker-0.6B, top 10;
  - `llm-raw` / `llm-norm`: the LLM retriever plus grounding;
  - `gold`.
- **Evidence shown to the judge**: we search and score by single sentence, then compare showing the
  judge the retrieved sentences alone vs. each one with the sentence before and after it. The
  neighbours are context only; the judge still cites sentence ids.
- **Judge** (J): KI:connect models zero-shot, the base small Qwen3 zero-shot, the fine-tuned small
  Qwen3.
  - Every judge returns strict JSON: verdict and evidence sentence ids.
  - Code checks that the ids exist in the given evidence; a `supported` without valid evidence is
    rejected and counted.
  - A malformed answer is counted (S4) and never becomes a verdict.

## Evaluation method
**Step 1, claim.**
- No direct metric beyond its effect downstream: retrieval metrics and verdict F1 for raw vs.
  auto vs. gold.
- Fidelity: we read 50 `auto` claims by hand and count meaning drift (a hedge dropped, scope
  widened, a number changed). Normalisation is kept only if drift is rare *and* it improves
  retrieval.

**Step 2, retrieval** against gold evidence sentences (CNCV, Citation-Integrity, ours):
- hit@k (at least one gold sentence in the top k), recall@k (share of gold sentences found), MRR
  and nDCG@10, all at k = 3, 10 and 25;
- measured at the candidate-pool stage and at the stage that feeds the judge, so a ranking loss
  shows up separately from a recall loss (RefVerifier: 75% in the top 10 vs. 52% in the top 3);
- tokens and seconds per citation.

**Step 3, judge:**
- macro-F1 (the primary metric), per-class precision, recall and F1, and a confusion matrix,
  lenient and strict;
- **false-accept rate**: gold `not_supported` predicted `supported`. This is the S5 number, on the
  human sets and the synthetic negatives;
- rejected-evidence rate, malformed-output rate, tokens and cost.

**Oracle ablation:** every judge also runs with gold evidence. The gap (gold vs. retrieved) is what
retrieval costs us; the gap from gold to perfect is the judge's own error.

**Statistics:**
- The test sets are small (144 in CNCV), so every macro-F1 gets a 95% bootstrap CI (10,000
  resamples).
- Two configurations are compared with a paired bootstrap on the same items.
- We don't claim a winner when the CIs overlap.

**Keep-rule**, as in extraction: a change is kept if macro-F1 rises without the false-accept rate
rising. Disagreements with gold labels are checked by hand before being counted as model errors,
since benchmark labels contain errors (SciFact audit).

## Fine-tuning the small judge
- **Base:** Qwen3-4B (1.7B as a cheaper second option). QLoRA with `mlx-lm` on this Mac (M4,
  16 GB; a 4B model in 4-bit fits). 8B goes on the RWTH cluster if 4B falls short.
- **Training data:** CNCV train plus the Citation-Integrity train split, human labels only.
  - Input: claim plus evidence **as our best retriever returns it**, not only gold evidence, so the
    model learns to handle imperfect evidence.
  - Output: the JSON verdict plus evidence ids.
  - Tuning on CNCV dev only.
- **Test:** CNCV test, the Citation-Integrity test split, and our own set, never seen in training.
  - Compared against the same base zero-shot and against the KI:connect judges.
  - Reported in the same table, with the same metrics.

## Order of work
**One step at a time. After each step, report the result and wait for Dellwyn's approval before
starting the next one.**

0. [x] Save this plan as `experiments/claim_support/PLAN.md` and tick off steps there as they finish.
1. [x] Load CNCV and Citation-Integrity into one format: claim, marker, paragraph, cited sentences,
   gold evidence ids, label.
1b. [ ] Find the citing papers of CNCV's claims and add the citing paragraph, with the
   `trace-citing-papers` skill. `auto-paragraph` then also runs on the CNCV claims that have one.
2. [ ] Retrieval experiments (step 2 × claim raw/auto-sentence/auto-paragraph). This already answers "is step 1 needed?" for
   retrieval.
3. [ ] Zero-shot judge factorial on KI:connect, including the oracle ablation and evidence with vs.
   without neighbouring sentences.
4. [ ] Fine-tune the small judge, then evaluate.
5. [ ] Our own data:
   - select citations from `papers/test_set/*/grobid.tei.xml`, with the paragraph from the TEI;
   - fetch the open-access cited papers (arXiv, PMC; arXiv one request per 3 s) and run them
     through GROBID into sentences;
   - label them, then run the best configurations.
6. [ ] Write `results.md`; propose the pipeline for `src/`.

## Files (`experiments/claim_support/`)
| File | Does |
|---|---|
| `README.md`, `results.md` | How to run; the numbers, like `experiments/extraction/` |
| `load_datasets.py` | CNCV and Citation-Integrity → `datasets/<name>/{train,dev,test}.jsonl` |
| `select_our_citations.py`, `fetch_cited_papers.py` | Our citations, with the paragraph and the cited paper's sentences |
| `normalize_claims.py` | `auto` claims, cached per citation |
| `retrieve_evidence.py --retriever hybrid\|llm --query raw\|auto\|gold` | Ranked sentence ids |
| `judge_claims.py --judge <model> --evidence <run>` | Verdicts, evidence check |
| `evaluate_retrieval.py`, `evaluate_judge.py` | The metrics, bootstrap CIs, paired comparisons |
| `finetune_judge.py` | Builds the training JSONL and runs `mlx_lm.lora` |

- Datasets, our cited papers, model outputs and adapters are git-ignored, so `.gitignore` gets
  `experiments/claim_support/{datasets,cited_papers,runs,adapters}/`.
- **Reuse:**
  - `parse_grobid_tei` and `request_grobid_tei` from
    `temporal-worker/src/extraction/grobid_extraction.py`;
  - the OpenAI SDK pattern with `LLM_BASE_URL`, `LLM_MODEL` and `LLM_API_KEY` from
    `llm_activities.py`, pointed at KI:connect, or at a local `mlx_lm.server` for the small model.
- **Tooling:** `rank-bm25`, `sentence-transformers` and `mlx-lm` are run with `uv run --with`, so
  `pyproject` stays unchanged.

## Verification
- Each script runs on 10 items first, then on the full set.
- Every number in `results.md` comes from the evaluate scripts' output.
- 10 verdicts are spot-checked by hand against their evidence sentences.
- `uvx ruff check --select F,E9 experiments/claim_support`.
