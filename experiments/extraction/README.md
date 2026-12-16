# Reference extraction with GROBID (issue #21)

How well does [GROBID](https://github.com/kermitt2/grobid) extract a paper's references (REQ-F-02)
and the sentences that cite them? This folder holds the data and the lab record:

- **The extraction itself** is production code in the worker: [`temporal-worker/src/extraction/`](../../temporal-worker/src/extraction/).
- **The scripts that measure and improve it** are in the `improve-extraction` skill:
  [`.claude/skills/improve-extraction/`](../../.claude/skills/improve-extraction/). Its `SKILL.md`
  describes one round: select papers, measure, analyse the misses, fix, re-measure.
- **Here:** the paper sets ([`paper_sets/`](paper_sets/)), the downloaded papers and the miss
  analyses (git-ignored `papers/` and `miss_analysis/`), and the measured numbers ([results.md](results.md)).

The commands below run from the repo root, with:

```bash
SCRIPTS=.claude/skills/improve-extraction/scripts
```

## Setup

**GROBID** from docker-compose (`docker-compose up -d grobid`, image `grobid/grobid:0.9.1-crf`), or
installed natively (needs Java 21, outside the repo). Both serve on port 8070; set `GROBID_URL` for
another address.

```bash
git clone --depth 1 --branch 0.9.1 https://github.com/kermitt2/grobid.git ~/tools/grobid
cd ~/tools/grobid
./gradlew clean install -x test
./gradlew run          # service on localhost:8070, keep it running
curl localhost:8070/api/isalive   # -> true
```

The default configuration uses only the CRF models (Wapiti). They run natively on Apple Silicon and need no TensorFlow.

**Papers**, downloaded by hand into `experiments/extraction/papers/dev/`. That folder is git-ignored:
the papers are never committed (arXiv licenses don't allow redistribution). Only open-access arXiv
papers go there; paywalled papers stay outside the repo and are never downloaded by a script. Keep
requests at least 3 s apart:

```bash
mkdir -p experiments/extraction/papers/dev/1706.03762 && cd experiments/extraction/papers/dev/1706.03762
curl -sSL -o paper.pdf  https://arxiv.org/pdf/1706.03762
curl -sSL -o source.tar https://arxiv.org/e-print/1706.03762
mkdir source && tar -xzf source.tar -C source
```

Every paper must have `paper.pdf` and an unpacked `source/`. The LaTeX source provides the expected references:
each `\bibitem` in its `.bbl` or `.tex` files.

These 24 papers are the **dev set**: the linker and the link check were tuned on them.

**Test set** (held out: report on it, don't tune on it): 30 open-access papers across fields, listed
in [`paper_sets/test_set.csv`](paper_sets/test_set.csv) and downloaded into the git-ignored `experiments/extraction/papers/test/`:

```bash
uv run --project temporal-worker python $SCRIPTS/fetch_paper_set.py test
```

- 15 arXiv papers (mathematics, physics, astrophysics, statistics, electrical engineering, economics,
  biology), with the LaTeX source as answer key, as above.
- 15 PubMed Central open-access papers (medicine, biology, engineering, chemistry, environmental
  science, psychology), CC BY or CC0, from the PMC open-data bucket on AWS. The answer key is the
  publisher's JATS XML (`article.xml`): `<ref>` entries are the expected references, and each
  `<xref ref-type="bibr">` is one citation, tagged in its sentence.

`select_paper_set.py test` chose them (one query per field, first candidates that pass the checks) and
wrote `test_set.csv`; it only needs to run again to build a new set.

**Analysis set** (for finding out why citations are missed, not for reporting): 99 papers from
2024, one per arXiv category or journal, broader than the test set (50 arXiv categories, 49 PMC
journals), listed in `paper_sets/analysis_set.csv` and downloaded into the git-ignored `papers/analysis/`:

```bash
uv run --project temporal-worker python $SCRIPTS/select_paper_set.py analysis   # chose them, once
uv run --project temporal-worker python $SCRIPTS/fetch_paper_set.py analysis    # downloads them again
```

PMC papers are downloaded at two per second with a 30-second pause after every 10; arXiv keeps its
documented rate of one request every 3 seconds.

## Run

```bash
uv run --project temporal-worker python $SCRIPTS/evaluate_extraction.py experiments/extraction/papers/dev
uv run --project temporal-worker python $SCRIPTS/evaluate_extraction.py experiments/extraction/papers/test --reuse-tei   # saved GROBID output, seconds
```

It prints one row per paper, then the totals per stage (overall, per source, per citation style).

Then, to classify every missed citation and wrong link by its reason (reads the saved
`grobid.tei.xml`, so GROBID doesn't run again):

```bash
uv run --project temporal-worker python $SCRIPTS/analyse_misses.py experiments/extraction/papers/analysis
```

It writes the git-ignored `miss_analysis/<set>.json`: per paper, the number of misses for each reason, the wrong
links by reason, flags (references without years, repeated references) and up to 3 examples per
reason; and the totals over the set. The reasons are in the script's docstring.

For the hand check, `evaluate_extraction.py` also writes `grobid.tei.xml` and
`grobid_references.json` next to each PDF. The JSON holds:
- the extracted references, with their citing sentences and the marker that cites them in each;
- the citation markers still unlinked after all stages, with their sentence; every GROBID link the
  linker corrected and every link it added;
- the markers GROBID left as plain text (table rows, captions, label citations in the text), linked or not, with each table's caption and header;
- the wrong links found by the link check, by GROBID or the linker;
- the expected references that nothing matched;
- the extracted references that match nothing expected;
- the references with fewer citing sentences found than citations in the LaTeX source.

| File | Purpose |
|---|---|
| `temporal-worker/src/extraction/grobid_extraction.py` | Calls GROBID and parses its TEI output into references and citation markers (repairing its wrong sentence splits and references extracted twice), and finds the markers GROBID left as plain text in tables, captions and label citations in the text |
| `temporal-worker/src/extraction/citation_linking.py` | Corrects GROBID's author-year links and links the markers it left unlinked (numbered, author-year including APA, labels), on exact matches only |
| `temporal-worker/src/extraction/__init__.py` | `extract_references_and_citations`: all stages in order, the call the verifier will make |
| skill `scripts/count_bbl_references.py` | Reads the expected references from the LaTeX source |
| skill `scripts/count_latex_citations.py` | Counts the expected citations of each reference in the LaTeX source |
| skill `scripts/read_jats_ground_truth.py` | Reads the expected references, citations and citing sentences from a PMC paper's JATS XML |
| skill `scripts/check_citation_links.py` | Checks every link against the answer key: does the sentence really cite that reference? |
| skill `scripts/evaluate_extraction.py` | Runs the stages, compares them with the answer key, and prints the table and totals |
| skill `scripts/analyse_misses.py` | Classifies every missed citation and wrong link by reason and writes `miss_analysis/<set>.json` |
| skill `scripts/select_paper_set.py` | Selects a paper set across fields and writes its manifest (run once per set) |
| skill `scripts/fetch_paper_set.py` | Downloads the papers of a set's manifest |

## Results

See [results.md](results.md): what each column measures, the results per paper, the failure types
found and the takeaways.
