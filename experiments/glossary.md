# Glossary

The terms we use when we analyse extraction results. When a result, an issue or a PR uses one of
these words, it means exactly this.

## The paper

| Term | Meaning |
|---|---|
| **Reference** | One entry in the bibliography at the end of the paper. |
| **Citation marker** | The text in the body that points to a reference: `[12]`, `[3–5]`, `Smith et al. (2020)`, a superscript `4`. One marker can point to several references (`[3–5]` points to three). |
| **Citation** | One (citation marker, reference) pair. `[3–5]` is one marker but three citations. |
| **Citing sentence** | The sentence that contains a citation marker. |
| **Citation style** | How a paper writes its markers: **numbered** (`[12]`, superscripts), **author-year** (`Smith et al., 2020`), or **label** (`[Kat05]`, `[VSP+17]`). |

## The pipeline

| Term | Meaning |
|---|---|
| **Link** | Our pipeline's claim that a citation marker points to a given extracted reference. A citation is found only when it is linked. |
| **Unlinked marker** | A citation marker that was found in the text but points to no reference. |
| **Stages** | The four steps that produce links, in order: (1) **GROBID** tags markers and links some of them (as parsed by us: wrong sentence splits repaired, references extracted twice collapsed); (2) **correction** fixes author-year links GROBID got wrong; (3) **linker** links markers GROBID tagged but left unlinked; (4) **plain-text markers** finds markers GROBID didn't tag (in table rows, captions, and label citations in the text), then runs the linker on them. |

## The evaluation

| Term | Meaning |
|---|---|
| **Answer key** | The correct references and citations of a paper, read from its source, not its PDF: the LaTeX (`\bibitem`, `\cite`) for arXiv papers, the JATS XML for PubMed Central papers. |
| **Expected citation** | A citation in the answer key. |
| **Found citation** | An expected citation that our pipeline linked to the right reference. Counted per sentence: a reference cited twice in one sentence can be found once. |
| **Missed citation** | An expected citation that was not found. |
| **Wrong link** | A link to a reference the answer key's sentence doesn't cite. |
| **Uncheckable link** | A link whose sentence can't be matched to any answer-key sentence, so we can't say if it is right. Counted as found, since most are right. |
| **Reference recall** | Expected references that were extracted ÷ expected references. |
| **Reference precision** | Extracted references that match an expected one ÷ extracted references. |
| **Citation recall** | Found citations ÷ expected citations. Goes up when more markers get linked correctly. |
| **Link precision** | Correct links ÷ (correct + wrong links). Goes up only when wrong links are removed or fixed; adding links can at best keep it level. |
| **Miss reason** | Why a citation was missed, from `analyse_misses.py`. The first reason that applies is used, in this order: `reference_not_extracted`, `sentence_not_in_pdf`, `marker_not_linked`, `range_not_expanded`, `no_marker_label_style`, `no_marker_numbered`, `no_marker_author_year`, `citation_in_neighbouring_sentence`, `linked_to_other_reference`, `no_marker_nothing_visible`. |

## Paper sets

| Term | Meaning |
|---|---|
| **Test set** | Every paper analysed so far (`extraction/papers/test_set`, 153 papers). A change is kept only if it doesn't make the test set worse. Its `round` column says when each paper joined: 1 the hand-picked **dev set** (24), 2 papers from 2023 (30), 3 papers from 2024 (99). |
| **Analysis set** | The new papers of the round in progress (`extraction/papers/analysis_set`), whose misses we analyse and fix. Merged into the test set at the end of the round; empty between rounds. |
