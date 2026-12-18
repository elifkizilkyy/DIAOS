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

**Papers.** There are two paper sets, both listed in [`paper_sets/`](paper_sets/) and downloaded into
the git-ignored `experiments/extraction/papers/<set>/`. Papers are never committed (their licenses
don't allow redistribution), and only open-access papers are downloaded by a script; paywalled papers
are fetched by hand and stay outside the repo.

- **Test set** ([`test_set.csv`](paper_sets/test_set.csv)): every paper analysed so far, 153 papers.
  A change to the pipeline is kept only if it doesn't make this set worse. The `round` column says
  when a paper joined:
  1. 24 well-known arXiv papers, mostly machine learning, picked by hand (the "dev set" in
     [results.md](results.md));
  2. 30 papers from 2023 across fields (15 arXiv, 15 PubMed Central);
  3. 99 papers from 2024 across fields (50 arXiv categories, 49 PubMed Central journals).
- **Analysis set** ([`analysis_set.csv`](paper_sets/analysis_set.csv)): the new papers of the round in
  progress; empty between rounds. A round selects them, analyses their misses and fixes the causes,
  then merges them into the test set. The [skill](../../.claude/skills/improve-extraction/SKILL.md)
  describes the round.

```bash
uv run --project temporal-worker python $SCRIPTS/fetch_paper_set.py test_set         # download the test set
uv run --project temporal-worker python $SCRIPTS/select_paper_set.py 2025            # new analysis set, papers from 2025
uv run --project temporal-worker python $SCRIPTS/merge_analysis_set.py               # end of a round
```

Answer keys: an arXiv paper's LaTeX source (unpacked into `source/`; each `\bibitem` is an expected
reference, each `\cite` a citation), or a PubMed Central paper's JATS XML (`article.xml`; each `<ref>`
is an expected reference, each `<xref ref-type="bibr">` a citation, tagged in its sentence).

PMC papers are downloaded at two per second with a 30-second pause after every 10; arXiv keeps its
documented rate of one request every 3 seconds.

## Run

```bash
uv run --project temporal-worker python $SCRIPTS/evaluate_extraction.py experiments/extraction/papers/analysis_set
uv run --project temporal-worker python $SCRIPTS/evaluate_extraction.py experiments/extraction/papers/test_set --reuse-tei   # saved GROBID output, seconds
```

It prints one row per paper, then the totals per stage (overall, per source, per citation style).

Then, to classify every missed citation and wrong link by its reason (reads the saved
`grobid.tei.xml`, so GROBID doesn't run again):

```bash
uv run --project temporal-worker python $SCRIPTS/analyse_misses.py experiments/extraction/papers/analysis_set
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
| skill `scripts/select_paper_set.py` | Selects a new analysis set across fields, from a given year, and writes its manifest |
| skill `scripts/fetch_paper_set.py` | Downloads the papers of a set's manifest |
| skill `scripts/merge_analysis_set.py` | Moves the analysis set into the test set at the end of a round |

## Results

See [results.md](results.md): what each column measures, the results per paper, the failure types
found and the takeaways.
