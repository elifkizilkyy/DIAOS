---
name: improve-extraction
description: Measure and improve the GROBID reference and citation extraction (temporal-worker/src/extraction) on a new analysis set of papers, then merge it into the test set. Use when asked to evaluate the extraction, analyse its missed citations, select or fetch a paper set, or fix extraction or linking failures.
---

# Improve the reference and citation extraction

One round: pick new papers the pipeline hasn't seen (the analysis set), measure, find out why
citations are missed, fix the most common causes one at a time while the test set doesn't get worse,
then merge the analysis set into the test set. Terms (citation, link, stage, miss reason) are
defined in `experiments/glossary.md`; use them as defined there.

**Where things are**
- Production code: `temporal-worker/src/extraction/`. Fixes go here, nowhere else.
- Scripts: `.claude/skills/improve-extraction/scripts/`. Run them from the repo root with:
  `uv run --project temporal-worker python .claude/skills/improve-extraction/scripts/<script>.py`.
- Data and the lab record: `experiments/extraction/`:
  - `paper_sets/*.csv` (committed);
  - `papers/<set>/` and `miss_analysis/` (git-ignored);
  - `results.md` (the measured numbers, kept up to date).
- **Paper sets** (`paper_sets/<set>.csv`, papers in `papers/<set>/`):
  - `test_set`: every paper analysed so far (153 after round 3). The `round` column says when each
    joined: 1 the hand-picked dev papers, 2 papers from 2023, 3 papers from 2024. It guards against
    regressions: a fix may not make it worse.
  - `analysis_set`: the new papers of the round in progress; empty between rounds.

## 1. Select a new analysis set

- `analysis_set.csv` must be empty (header only); otherwise a round is still in progress.
- **Run `select_paper_set.py <year>`** with a publication year not used yet (2023 and 2024 are taken).
  It takes one paper per stratum (`STRATA`: arXiv categories and PMC journals, as broad as possible;
  add strata if you like), skips papers already in the test set, downloads them into
  `papers/analysis_set/` and writes `analysis_set.csv`. It is resumable.
- If the test set isn't downloaded yet: `fetch_paper_set.py test_set`.
- **Open access only.** PMC at 2 papers per second with a 30 s pause every 10, arXiv one request
  every 3 s (it blocks by IP). Paywalled papers are fetched by hand on the RWTH network, never by a
  script, and kept outside the repo.

## 2. Measure the "before"

Start GROBID (`docker-compose up -d grobid`, or by hand on port 8070; `GROBID_URL` overrides).

- **First run on a new set:** `evaluate_extraction.py experiments/extraction/papers/<set>`. It calls
  GROBID and saves each paper's `grobid.tei.xml`.
- **Every later run:** add `--reuse-tei`. GROBID's output doesn't change, so a run takes seconds.
- **Record the totals** (per stage, source and style) for the analysis set and the test set. The
  analysis set's numbers are the pipeline on unseen papers; keep them as the "before".

## 3. Analyse the misses

`analyse_misses.py experiments/extraction/papers/<set>` writes
`experiments/extraction/miss_analysis/<set>.json`:
- a reason for every missed citation, counted per paper;
- up to 3 examples per reason and paper;
- the wrong links, with which stage made them.

1. Rank the reasons by misses **and** by number of papers. A cause in 50 papers beats a larger one in 1.
2. Read the examples of the top reasons, and the TEI where needed.
3. Separate the three kinds of cause:
   - **pipeline errors**, which we fix;
   - **answer-key artefacts** (the LaTeX or JATS reader is wrong), fixed in the scripts and
     measured separately;
   - **PDF losses** (text not in the PDF), reported but not fixable.

## 4. Checkpoint: wait for approval

Present the ranked causes with paper IDs and examples, and the fix proposed for each. **Do not
change code until the user approves.**

## 5. Fix one cause at a time

After each fix, re-measure the analysis set and the test set with `--reuse-tei`. Keep the fix only
if it helps the analysis set and the test set doesn't get worse (recall or link precision); look at
every new wrong link. The rules, learned the hard way:

- **Deterministic, exact matches only.** Link only when exactly one reference fits. A wrong link is
  worse than a missing one: the claim would be checked against the wrong paper. Giving up right
  links to remove wrong ones is fine (the second-reference-list guard does).
- **Decide per paper where you can.** A style rule applied to every sentence breaks the papers that
  don't use the style. Example: "citation after the period" moved `Lemma [21] Let F …` in a math
  paper until it became a majority vote over the paper.
- **Check what an answer-key change does to the "before".** Measure it with the old pipeline, so
  the gain is not credited to the fix.
- **When a "fix" makes numbers worse, find out why.** Don't tune around it. Example: narrowing the
  LaTeX after-period rule lost 11 links, because the broad rule also repaired the answer key at
  `Refs.~\cite`.
- **Keep the analysis in step with the pipeline.** If the pipeline changes how sentences are read,
  `analyse_misses.py` must read them the same way, or misses are misclassified.

## 6. Finish the round

1. **Report before → after** for the analysis set and the test set.
2. **Add a unit test per fix** in `temporal-worker/tests/unit/extraction/`, using small TEI
   snippets. Run them with `cd temporal-worker && uv run pytest tests/unit/extraction`.
3. **Update the docs:**
   - `experiments/extraction/results.md`: a section per round, with a table of fixes and their
     effect, and what is left;
   - `experiments/glossary.md`, if a term changed;
   - `docs/failure-log.md`, for new failure types;
   - `docs/architecture.md`, if the module's structure changed.
4. **Merge the analysis set into the test set**, after the round is committed:
   `merge_analysis_set.py`. It adds the rows to `test_set.csv` with the next round number, moves the
   papers into `papers/test_set/` and empties `analysis_set.csv`. Update the paper counts in this
   file, the glossary and the README.
