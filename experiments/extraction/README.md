# Reference extraction with GROBID (issue #21)

A standalone experiment, separate from the worker: how well does [GROBID](https://github.com/kermitt2/grobid)
extract a paper's references (REQ-F-02) and the sentences that cite them?

## Setup

**GROBID, installed natively** (no Docker; needs Java 21, outside the repo):

```bash
git clone --depth 1 --branch 0.9.1 https://github.com/kermitt2/grobid.git ~/tools/grobid
cd ~/tools/grobid
./gradlew clean install -x test
./gradlew run          # service on localhost:8070, keep it running
curl localhost:8070/api/isalive   # -> true
```

The default configuration uses only the CRF models (Wapiti). They run natively on Apple Silicon and need no TensorFlow.

**Papers**, downloaded by hand into a folder outside the repo. Only open-access arXiv papers;
paywalled papers are never downloaded by a script. Keep requests at least 3 s apart:

```bash
mkdir -p ~/diaos-papers/1706.03762 && cd ~/diaos-papers/1706.03762
curl -sSL -o paper.pdf  https://arxiv.org/pdf/1706.03762
curl -sSL -o source.tar https://arxiv.org/e-print/1706.03762
mkdir source && tar -xzf source.tar -C source
```

Every paper must have `paper.pdf` and an unpacked `source/`. The LaTeX source provides the expected references:
each `\bibitem` in its `.bbl` or `.tex` files.

## Run

From the repo root (uv installs `requests`, the only dependency, from the script's inline metadata):

```bash
uv run experiments/extraction/evaluate_extraction.py ~/diaos-papers
```

The script prints one row per paper. For the hand check, it also writes `grobid.tei.xml` and
`grobid_references.json` next to each PDF. The JSON holds:
- the extracted references, with their citing sentences;
- the unlinked citation markers;
- the expected references that nothing matched;
- the extracted references that match nothing expected.

| File | Purpose |
|---|---|
| `extract_with_grobid.py` | Calls GROBID and parses its TEI output into references with citing sentences |
| `count_bbl_references.py` | Reads the expected references from the LaTeX source |
| `evaluate_extraction.py` | Compares the two and prints the table |

## Results

See [results.md](results.md): what each column measures, the results per paper, the failure types
found and the takeaways.
