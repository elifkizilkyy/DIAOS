# GROBID reference extraction: results (issue #21)

Measured on 2026-12-16 with GROBID 0.9.1 (CRF models, citation consolidation off). How to
reproduce: see [README.md](README.md). Terms: see the [glossary](../glossary.md).

| Set | Papers | Ref. recall | Ref. precision | Citation recall | Link precision |
|---|---|---|---|---|---|
| **Test set: all papers analysed so far** | 153 | **97.9%** | **98%** | **87.4%** | **99.5%** |
| Round 1, "dev": ML, vision, NLP, physics (arXiv); the pipeline was built on it | 24 | 99.0% | 97.5% | 91.0% | 99.9% |
| Round 2, "test": 2023, across fields; held out while measured here | 30 | 97.3% | 98.4% | 86.5% | 98.8% |
| Round 3, "analysis": 2024, across fields; used to find and fix failures | 99 | 97.8% | 97.7% | 86.7% | 99.5% |

These are the numbers of the current pipeline, and so are all tables below. The only older numbers
are the "before" ones in "Fixes from the miss analysis".

**Paper sets since 2026-12-18:** all three sets above now form one test set
([`paper_sets/test_set.csv`](paper_sets/test_set.csv); its `round` column says which set a paper came
from). New papers start in an analysis set and join the test set once their round is done (see the
[README](README.md)). The sections below still use the old names: "dev set" is round 1, "test set"
round 2 and "analysis set" round 3.

## What the columns measure

The columns measure three different steps, so a paper can score 100% on one and less on another.

**1. Reference list: did GROBID split it into the right entries?**
Each expected reference (a `\bibitem` from the paper's LaTeX source) is paired with at most one
extracted entry, the one whose *whole reference text* overlaps most (Jaccard ≥ 0.5 on words, after
removing LaTeX commands, braces and hyphens). The title isn't used for pairing, so an entry counts
as found even if GROBID later parsed its fields wrongly.

- **Expected:** number of references in the LaTeX source.
- **Extracted:** number of entries GROBID returned.
- **Ref. recall:** expected references found ÷ expected. Did it miss any?
- **Ref. precision:** extracted entries that are real references ÷ extracted. Did it invent any?

A merged entry, meaning two references extracted as one, still counts as found for one of the two.
Recall can therefore look high while that entry's fields are wrong. The field columns below catch that.

**2. Fields: within the entries found, are they filled in correctly?** Computed over the matched entries only.

- **Title correct:** at least 90% of the extracted title's words occur in the expected reference.
  An empty title counts as wrong.
- **Year correct:** the extracted year occurs in the expected reference.

**3. Citing sentences: are the citation markers in the text linked to their references?**

The ground truth is every citation command (`\cite`, `\citep`, `\citet`, `\newcite`, ...) in the
text LaTeX compiles: the main file and the files it `\input`s, without comments. `\citep{a,b}` is
one citation of `a` and one of `b`.

Each link (a citing sentence attached to a reference) is checked against the LaTeX source by
[`check_citation_links.py`](../../.claude/skills/improve-extraction/scripts/check_citation_links.py): does that sentence's `\cite` include the
reference's key? See "Precision and recall of the citation links".

- **Citations:** number of citations of expected references in the LaTeX source.
- **Citation recall:** for each reference, its linked sentences that are not known to be wrong,
  capped at its number of citations, summed and divided by Citations. Did we find each citation?
  A reference cited twice in one sentence can only be found once, so this slightly understates it.
- **Link precision:** correct links ÷ checked links (correct or wrong). Is each link right?
- **GROBID** is GROBID's own links as we parse them, with wrong sentence splits repaired and
  references extracted twice collapsed. **Ours** is after all four stages: [our linker](../../temporal-worker/src/extraction/citation_linking.py)
  corrects GROBID's author-year links and links the markers GROBID left unlinked, and the markers
  GROBID left as plain text (tables, captions, labels) are found and linked too.

## Citation styles

How citations appear in the text and how the reference list is laid out:

- **numbered:** `[14]` in the text, references numbered 1, 2, 3, …
- **author-year:** `(Peters et al., 2018a)` in the text, references sorted alphabetically.
- **label:** `[BMR+20]` (GROBID often writes `[BMR + 20]`), built from authors' initials and the year.
- **two-column** is a page layout, not a citation style; it's listed because two-column text is
  harder to read from a PDF.

GROBID handles numbered citations best and label styles worst, so the style explains most of the
differences between papers.

## Paper set

Papers were chosen to vary the field, the citation style and the length. Each needs a LaTeX source
with a `\bibitem` bibliography, which is the ground truth. Five candidates were dropped for that
reason:
- Adam (1412.6980), PPO (1707.06347) and the LIGO detection paper (1602.03837) were submitted to
  arXiv as PDF only, so there is no bibliography to compare against.
- Concrete Problems in AI Safety (1606.06565) uses biblatex, whose `.bbl` holds `\entry` records,
  not `\bibitem`s.
- Perelman's Ricci flow paper (math/0211159) types its references by hand under `\section*{References}`.

The set therefore misses biblatex and hand-typed bibliographies, and papers without LaTeX source.
Those need hand-labelled ground truth (#20).

## Results: dev set

| Paper | Citation style | Expected | Extracted | Ref. recall | Ref. precision | Title correct | Year correct | Citations | Citation recall GROBID | Citation recall ours | Link precision GROBID | Link precision ours |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1207.7214 ATLAS Higgs discovery | numbered, physics | 141 | 145 | 99% | 97% | 92% | 95% | 182 | 89% | 95% | 100% | 99% |
| 1301.3781 word2vec | numbered | 32 | 32 | 100% | 100% | 94% | 94% | 68 | 97% | 99% | 100% | 100% |
| 1312.6114 VAE | label | 17 | 18 | 100% | 94% | 94% | 100% | 24 | 92% | 100% | 100% | 100% |
| 1406.2661 GAN | numbered | 31 | 31 | 100% | 100% | 100% | 100% | 44 | 98% | 98% | 100% | 100% |
| 1409.0473 Attention (Bahdanau) | author-year | 29 | 29 | 100% | 100% | 100% | 100% | 62 | 74% | 95% | 100% | 100% |
| 1411.4028 QAOA | numbered, physics | 5 | 5 | 100% | 100% | 100% | 80% | 5 | 100% | 100% | 100% | 100% |
| 1505.04597 U-Net | numbered | 14 | 14 | 100% | 100% | 100% | 86% | 24 | 92% | 100% | 100% | 100% |
| 1506.02640 YOLO | numbered, two-column | 39 | 39 | 100% | 100% | 95% | 90% | 74 | 68% | 86% | 100% | 98% |
| 1512.03385 ResNet | numbered, two-column | 50 | 50 | 100% | 100% | 96% | 100% | 177 | 82% | 92% | 100% | 100% |
| 1602.04938 LIME | numbered, ACM two-column | 29 | 30 | 100% | 97% | 97% | 100% | 50 | 98% | 100% | 100% | 100% |
| 1603.02754 XGBoost | numbered, ACM two-column | 25 | 26 | 100% | 96% | 100% | 88% | 45 | 89% | 96% | 100% | 100% |
| 1608.06993 DenseNet | numbered, two-column | 43 | 43 | 100% | 100% | 98% | 79% | 99 | 88% | 98% | 100% | 100% |
| 1609.02907 GCN | author-year | 32 | 32 | 100% | 100% | 100% | 100% | 83 | 87% | 88% | 100% | 100% |
| 1703.06870 Mask R-CNN | numbered, two-column | 45 | 46 | 100% | 98% | 100% | 82% | 155 | 83% | 95% | 100% | 100% |
| 1706.03762 Transformer | numbered | 40 | 40 | 100% | 100% | 98% | 100% | 76 | 76% | 100% | 100% | 100% |
| 1810.04805 BERT | author-year | 56 | 55 | 98% | 100% | 98% | 96% | 100 | 76% | 88% | 100% | 100% |
| 1907.11692 RoBERTa | author-year | 51 | 51 | 100% | 100% | 100% | 96% | 110 | 71% | 93% | 86% | 100% |
| 1910.10683 T5 | author-year, 67 pages | 133 | 132 | 99% | 100% | 98% | 100% | 285 | 76% | 92% | 96% | 100% |
| 2005.11401 RAG | numbered | 68 | 69 | 100% | 99% | 100% | 100% | 130 | 92% | 98% | 100% | 100% |
| 2005.14165 GPT-3 | label (`[BMR+20]`), 75 pages | 144 | 158 | 95% | 87% | 95% | 96% | 236 | 29% | 65% | 100% | 100% |
| 2010.11929 ViT | author-year | 58 | 58 | 100% | 100% | 98% | 100% | 100 | 82% | 94% | 100% | 100% |
| 2106.09685 LoRA | author-year | 62 | 63 | 100% | 98% | 100% | 95% | 139 | 78% | 93% | 100% | 100% |
| 2201.11903 Chain-of-thought | author-year | 86 | 84 | 97% | 99% | 95% | 89% | 151 | 65% | 92% | 92% | 99% |
| 2203.02155 InstructGPT | author-year, 68 pages | 91 | 91 | 100% | 100% | 99% | 100% | 184 | 90% | 90% | 100% | 100% |
| **All 24** | | **1,321** | **1,341** | **99.0%** | **97.5%** | **97.1%** | **95.6%** | **2,603** | **77.1%** | **91.0%** | **98.5%** | **99.9%** |

GROBID took 1.5–8.8 s per paper. DOIs are rarely extracted because most of these papers don't
print them; RAG (30%) and chain-of-thought (27%) are the exceptions. arXiv IDs are found where the
reference prints one.

### Where the year is "wrong"

Year correct counts 57 of the 1,308 found references as wrong. They fall into three groups:

| Group | Count | Papers |
|---|---|---|
| **Wrong year extracted** | 26 | DenseNet 8, Mask R-CNN 8, GPT-3 5, YOLO 3, BERT 1, chain-of-thought 1 |
| **Year printed but not extracted** | 16 | chain-of-thought 8 (`2022a`-style years), word2vec 2, RoBERTa 2, others 1 each |
| **Reference prints no year** | 15 | ATLAS 7 (arXiv-only references), XGBoost 3, U-Net 2 (web pages), LoRA 2, DenseNet 1 |

The third group is not a GROBID error: the metric counts an empty year as wrong even when the
reference has none. Only the first two groups are real errors (42, or 3.2%).

The first group is the dangerous one. In the CVPR-style papers (DenseNet, Mask R-CNN, YOLO), each
reference ends with the pages that cite it, e.g. `In CVPR, 2016. 1, 2, 3, 4, 5, 6`. GROBID then
builds the year from the last page number: 2016 becomes **2006**, and `In ICCV, 2015. 1, 2, 3, 4, 6`
also becomes 2006. The result is a plausible year that is silently wrong. Any match that relies on
the year (REQ-F-05) would then fail and report `metadata_mismatch` for a correct reference.

### Where citing sentences are missing

GROBID misses 597 of the 2,603 citations; after all our stages, 235 are still missed. By citation style:

| Style | Papers | Citations | Found by GROBID | Found by ours |
|---|---|---|---|---|
| Numbered | 13 | 1,129 | 86% | 96% |
| Author-year | 9 | 1,214 | 78% | 92% |
| Label (GPT-3, VAE) | 2 | 260 | 35% | 68% |

What GROBID misses, and why:

- **Tables and figures:** 237 citations (9.1%) sit inside tables or figures, which GROBID doesn't
  split into sentences (now mostly found, see "Citations in tables and captions"). This is most of the gap in the numbered papers: 30% of YOLO's citations,
  24% of the Transformer's, 23% of Mask R-CNN's and 18% of ResNet's are in tables.
- **Unlinked author-year markers:** markers with disambiguated years (`2014a`, `2019c`,
  `Mikolov et al., 2013b,a`), years missing entirely (`Radford et al., b`), and `inter alia` are
  recognised but not linked. T5 has 35 such markers, chain-of-thought 29 and LoRA 19.
- **Unrecognised labels:** GPT-3's labels like `[VSP + 17]` are mostly not recognised as citations,
  so GROBID misses 168 of its 236 citations, and nothing reports them. We find half of them; see
  "What is left" for the rest.
- **Grouped markers:** runs like `[5] [38] [31] [14]` that GROBID keeps as one unlinked marker.

The per-reference view hides part of this: with GROBID's links alone, ResNet has a citing sentence for every reference, but
misses 18% of its citations, e.g. 13 of 26 citations of VGG (10 of them in tables).

### Linking the unlinked markers

GROBID recognised 140 markers as citations but left them without a target. In the TEI they are
`<ref type="bibr">` elements without a `target`: `<ref type="bibr">Cho et al., 2014a)</ref>` next to
a linked `<ref type="bibr" target="#b7">Cho et al. (2014b)</ref>`. GROBID's parsed year drops the
letter (`2014a` and `2014b` both become 2014), so it can't tell the two Cho 2014 papers apart.

[`citation_linking.py`](../../temporal-worker/src/extraction/citation_linking.py) parses each unlinked marker and links it only
on an exact match. A wrong link is worse than a missing one, because the claim would be judged
against the wrong paper. A citation that matches no reference, or several, stays unlinked.

- **Author-year** (`Cho et al., 2014a`, `Roy and Roth, 2015`, `Radford et al., b`, with text such as
  `inter alia` or `GPT-3 (` around it): the first author's surname, for "X and Y" the second
  author right after "and", and the year with its letter, all as printed in the reference's raw text
  (`Cho, K., … (2014a).`). Accents and case are ignored. If several references still match, the
  number of authors decides ("X and Y" two, "X et al." three or more).
- **Numbered** (`[5] [38] [31] [14] [17] [28]`, `8]`): each number goes to the reference GROBID
  linked that number to elsewhere in the paper. A number never linked takes the offset between number
  and list position from its nearest linked neighbours, when both agree. Counting list positions
  alone would go wrong after a junk or merged entry.

The linker adds 136 links and leaves 15 of the 140 markers unlinked, all for a reason:

- **Not citations** (9): `[CLS]`, `[SEP]`, `[MASK ]`, table headers (`16 32 64`, `64`, `[`), the
  interval `[0, 2]` (`[0,`, `2]`) and `Vietnam (1945-46)`.
- **No reference to link to** (3): GROBID merged Mnih & Hinton 2009, Lin 2004 and Zelikman 2022 into
  the entry before them.
- **Fragments** (3): `(Clark et`, `2019;` and `et al., 2019;`, where GROBID cut the marker apart.

Every added link was checked by hand against the reference it points to; the JSON lists them under
`added_links`. One wrong link in the first version was fixed before measuring: `Allen-Zhu & Li,
2019` went to the three-author "Allen-Zhu, Li, and Song", because GROBID had split "Allen-Zhu" into
two authors in the right reference. The first author is therefore read from the raw text, and the
second author must follow "and".

### Citations in tables and captions

GROBID keeps figures and tables as their own TEI elements: `<figure>` and `<figure type="table">`,
each with a caption (`<figDesc>`, split into sentences) and, for tables, the cells:

```xml
<figure type="table" xml:id="tab_0"><head>Table 2 :</head>
  <figDesc><div><p><s>The Transformer achieves better BLEU scores than ...</s></p></div></figDesc>
  <table><row><cell>Model</cell><cell cols="2">BLEU EN-DE EN-FR</cell>...</row>
         <row><cell>ByteNet [18]</cell><cell>23.75</cell>...</row>
```

But it tags almost no citations there: 10 in captions and none in the 112 tables, while the text
holds `ByteNet [18]` as plain text. `find_figure_and_table_citation_markers` in
[`grobid_extraction.py`](../../temporal-worker/src/extraction/grobid_extraction.py) finds them with a pattern (numbered `[18]`,
`[57, 58]`, or author-year with a year, `Wu et al. (2016)`) in the caption text GROBID didn't tag and
in every table row. They start unlinked and go through the same linker, so they are only linked on an
exact match. Each table row with a marker becomes one citing "sentence" (its cells joined by ` | `);
the caption and the header row are kept as its `table_context`, since a row like `ByteNet [18] |
23.75` means nothing without them. The link check splits the LaTeX tables into rows at `\\` to align
each row on its own.

It finds 161 markers and links 134 of them, adding 136 links (115 distinct row or sentence and
reference pairs): 87 correct, 27 uncheckable and 1 "wrong", which is a false alarm (GROBID merged two
ATLAS table rows into one, `[106] [128]`, and the check aligned it to the first LaTeX row only). The
27 left unlinked are all for a reason:

- **Not citations** (12): the pattern also catches dataset, venue and team names with a year, such as
  `VOC 2007`, `ICLR 2021` and `IMCB-SG (2014`. They match no reference, so they stay unlinked.
- **Numbers the paper never uses in its text** (6, GCN): the body cites author-year, and only the
  table uses numbers like `ManiReg [3]`, so there is no number map to learn from.
- **Neighbours disagree** (8 markers, ATLAS `[57]`–`[65]`): cited only in a table, and GROBID split
  some entries that list several papers, so the offsets of the nearest linked numbers differ (−1
  and +3).
- **No exact match** (1): `Luong et al. (2015` in the Transformer, whose `[23]` next to it is linked.

Citations drawn inside figure images aren't in the text at all and can't be found this way.

### Precision and recall of the citation links

**How links are checked.** Counting sentences per reference can't tell whether a sentence really cites
the reference it was linked to; a wrong link could even count as a hit. So every link is checked
against the LaTeX source by [`check_citation_links.py`](../../.claude/skills/improve-extraction/scripts/check_citation_links.py): the PDF sentence is
aligned to the LaTeX sentence with the most similar words, and the link is correct if that sentence's
`\cite` includes the reference's key. Recall counts only links not found wrong.

**GROBID's own links are not always right.** GROBID matches the cited surname against *any* name in a
reference, including first names and later authors:

- RoBERTa (12 links): `Yang et al., 2019` (XLNet, by Zhilin Yang) → "**Yang** You, Jing Li, …", whose first name is Yang.
- T5 (8): `Yang et al., 2019` → "**Yang** Liu. Fine-tune BERT for extractive summarization".
- Chain-of-thought (7): `Brown et al., 2020` (GPT-3) → "Jared Kaplan, …, Tom B **Brown**, …", Brown being 4th author.

These are silent: the claim would be checked against the wrong paper. So the linker also re-checks
every author-year link GROBID made, with the same exact match. Where it finds a single, different
reference, it replaces GROBID's link; where it can't decide, GROBID's link stays. Numbered links are
left alone (none was wrong). It corrected 30 links, all checked by hand and all right: the 27 above,
plus 3 in LoRA where GROBID linked `Radford et al., b` to GPT-3 (the check missed those, because the
same sentence also cites GPT-3).

**Four stages**, from GROBID alone to all of our steps:

| Stage | Citation recall | Link precision | Wrong links |
|---|---|---|---|
| GROBID | 2,006 / 2,603 = 77.1% | 1,887 / 1,915 = 98.5% | 28 |
| + correct GROBID's author-year links (30 corrected) | 2,035 / 2,603 = 78.2% | 1,915 / 1,916 = 99.9% | 1 |
| + link the unlinked markers (136 added) | 2,168 / 2,603 = 83.3% | 2,036 / 2,038 = 99.9% | 2 |
| + plain-text markers: tables and captions (136 added), labels in the text (91 added) | **2,368 / 2,603 = 91.0%** | **2,190 / 2,193 = 99.9%** | 3 |

By citation style, GROBID → ours:

| Style | Citations | Citation recall | Link precision |
|---|---|---|---|
| Numbered | 1,129 | 86.3% → **95.6%** | 100% → 99.8% |
| Author-year | 1,214 | 77.6% → **91.5%** | 96.9% → 99.9% |
| Label (GPT-3, VAE) | 260 | 34.6% → **68.5%** | 100% → 100% |

**Three links still count as wrong; the first two are false alarms of the check:**
- the merged ATLAS table row above;
- two sentences GROBID glued together (`… (Ouyang et al., 2022).The second is LaMDA (Thoppilan et
  al., 2022) …`, no space): the check aligned the pair to the first LaTeX sentence only, so the
  correct LaMDA link looks wrong;
- YOLO's `… fast. [5] [38] … However, …`: the markers come after the period in a paper that
  otherwise cites before it, so they stay with the next sentence. Right reference, wrong sentence.

**Limits of the check.** 198 links (8%) can't be checked, almost all sentences GROBID mangled (table
rows, bullet lists, fragments); 2 more point to merged entries (Graves/Gururangan, Zaremba/Zelikman),
extraction errors already counted in recall. A wrong link also passes when its sentence happens to
cite the wrongly linked paper too, as in LoRA. Its first version reported 5 alignment errors as wrong
links (a sentence repeated with a different citation, a sentence starting with math, 3 sentences
mixed with table text); they were fixed before measuring, at the cost of one real T5 wrong link now
counted as uncheckable (since corrected anyway). The JSON lists every correction under
`corrected_links` and every remaining wrong link under `wrong_links`.

## Test set

30 open-access papers from 2023, none of them used for tuning, chosen by
[`select_paper_set.py`](../../.claude/skills/improve-extraction/scripts/select_paper_set.py): one query per field, the first candidates that pass
the checks (listed in [`paper_sets/test_set.csv`](paper_sets/test_set.csv)). 15 come from arXiv, with the LaTeX source as
answer key. 15 come from the PubMed Central open-access subset (CC BY), whose answer key is the
publisher's JATS XML: each `<ref>` is an expected reference, and each `<xref ref-type="bibr">` is a
citation, tagged in its sentence ([`read_jats_ground_truth.py`](../../.claude/skills/improve-extraction/scripts/read_jats_ground_truth.py)).
Ranges like `[3–5]` are tagged as 3 and 5 only, so the reader fills in 4; BMJ tags `11–18` as one
citation of 11, so the reader expands its numbers along the reference list.

| | Papers | Ref. recall | Ref. precision | Citation recall GROBID → ours | Link precision GROBID → ours |
|---|---|---|---|---|---|
| Dev set (ML-heavy arXiv) | 24 | 99.0% | 97.5% | 77.1% → 91.0% | 98.5% → 99.9% |
| **Test set** | 30 | **97.3%** | **98.4%** | **83.4% → 86.5%** | **98.8% → 98.8%** |
| arXiv | 15 | 96.4% | 98.5% | 75.2% → 81.5% | 99.7% → 99.7% |
| PubMed Central | 15 | 98.0% | 98.3% | 89.1% → 89.9% | 98.2% → 98.2% |
| Numbered | 18 | 98.7% | 98.6% | 89.3% → 90.3% | 98.5% → 98.5% |
| Author-year | 10 | 94.7% | 97.9% | 76.5% → 79.1% | 99.2% → 99.2% |
| Label | 2 | 100% | 100% | 56.2% → 86.2% | 100% → 100% |

What it shows:

- **Reference extraction generalises:** 97% recall and 98% precision across fields, as on the dev set.
- **Our linking adds 3.1 points of recall** (76 citations) without a new wrong link. About half
  comes from the two label-style mathematics papers, now at 90% and 79% (GROBID: 71% and 30%).
- **19 of the 25 wrong links are in two papers** whose style places the citation after the period
  (`… outcomes.⁷ Nonetheless, …`). GROBID splits the sentence at the period and attaches the
  citation to the *next* one; the repair removed most of these. In ACS Omega (15 left), GROBID
  glues several sentences into one, or links `[11]`–`[14]` to references 16–19; in BMJ Open, 4 are
  left. Without these two papers, link precision is 99.7%.

Failures the dev set didn't have:

- **Digits that aren't text** (stat.AP, 2301.00440): the PDF uses old-style figures (`/two.osf`)
  without a Unicode mapping, so its text has no digits. Every year is missing (`(Karner et al., ;
  Rowangould, )`), GROBID can't link a single citation (0% recall), and nothing reports it.
- **Two reference lists in one PDF** (stat.ME, 2301.00325): arXiv compiles the paper and its
  supplement into one PDF, each numbered from 1, and GROBID can't tell which list `[5]` refers to.
  No checked link is wrong here any more, but recall is only 72%. The linker's guard needs a
  "References" heading between the lists, which this paper doesn't have.
- **Two references with the same author and year without a letter** (psychology,
  PMC11447965): two papers by "McElroy et al. (2020)"; GROBID picks one, and 4 links go to the wrong one.
  Our linker sees two candidates and leaves GROBID's link.

Smaller ones: 1 link to a revtex footnote stored in the bibliography (`Note1`), and 1 numbered link
in eess.SP to check by hand.

**Answer-key fixes the test set brought out**, all in the evaluation, none in the pipeline (the dev-set
numbers are unchanged):

- arXiv compiles *every* `.tex` file with `\begin{document}` in the top folder and joins the PDFs; the
  reader took only the largest (the supplement, in stat.ME). It now reads all of them.
- A citation of several numbers tagged as one xref to the first reference (BMJ's `11–18` and `11 12`,
  Frontiers' `(37)(38)(39)`) is expanded along the reference list. This added 38 citations and
  turned 4 "wrong" links into right ones (found by the miss analysis, see below).
- `\bibitem`s are read without comments: hep-th's INSPIRE style comments out the titles (not printed),
  and number theory had 12 commented-out entries.
- An `\href` target can hold an unescaped `%` (`abs/2010A%26A…`), which cut astrophysics references
  short; its target is emptied before comments are removed.
- Unprinted parts of a `.bbl` entry no longer count as words (`\href` and `\mn@doi` targets,
  `\bibinfo{author}` field names), and years count as words, because title-less references
  ("Arzoumanian D., et al., 2011, A&A, 529, L6") differ in little else.

Together they raised the test set's measured reference recall from 87.8% to 97.3%. Without the test
set, these would have been silent errors in our own measurement.

Per paper:

| Paper | Source | Field | Style | Refs | Ref. recall | Ref. precision | Citations | Citation recall (GROBID → ours) | Link precision (ours) |
|---|---|---|---|---|---|---|---|---|---|
| [2301.00898](https://arxiv.org/abs/2301.00898) | arxiv | mathematics: combinatorics | label | 32 | 100% | 100% | 83 | 71% → 90% | 100% |
| [2301.00398](https://arxiv.org/abs/2301.00398) | arxiv | mathematics: probability | numbered | 26 | 100% | 100% | 49 | 76% → 76% | 100% |
| [2301.00518](https://arxiv.org/abs/2301.00518) | arxiv | mathematics: number theory | label | 22 | 100% | 100% | 47 | 30% → 79% | 100% |
| [2301.00387](https://arxiv.org/abs/2301.00387) | arxiv | computer science: algorithms | author-year | 71 | 100% | 99% | 53 | 83% → 85% | 100% |
| [2301.00361](https://arxiv.org/abs/2301.00361) | arxiv | physics: high-energy theory | numbered | 32 | 100% | 97% | 62 | 100% → 100% | 100% |
| [2301.00472](https://arxiv.org/abs/2301.00472) | arxiv | physics: condensed matter | author-year | 33 | 91% | 97% | 39 | 92% → 92% | 97% |
| [2301.00382](https://arxiv.org/abs/2301.00382) | arxiv | physics: optics | numbered | 54 | 100% | 100% | 91 | 98% → 100% | 100% |
| [2301.00481](https://arxiv.org/abs/2301.00481) | arxiv | astrophysics: galaxies | author-year | 84 | 96% | 98% | 160 | 68% → 76% | 100% |
| [2301.00313](https://arxiv.org/abs/2301.00313) | arxiv | astrophysics: stars | author-year | 72 | 97% | 99% | 90 | 91% → 98% | 100% |
| [2301.00325](https://arxiv.org/abs/2301.00325) | arxiv | statistics: methodology | numbered | 20 | 100% | 95% | 32 | 62% → 72% | 100% |
| [2301.00440](https://arxiv.org/abs/2301.00440) | arxiv | statistics: applications | author-year | 64 | 75% | 94% | 84 | 0% → 0% | - |
| [2301.00340](https://arxiv.org/abs/2301.00340) | arxiv | electrical engineering: signal processing | numbered | 38 | 100% | 100% | 85 | 91% → 91% | 99% |
| [2301.00322](https://arxiv.org/abs/2301.00322) | arxiv | electrical engineering: control | numbered | 20 | 100% | 100% | 31 | 94% → 94% | 100% |
| [2301.01362](https://arxiv.org/abs/2301.01362) | arxiv | economics: econometrics | author-year | 41 | 100% | 100% | 60 | 92% → 92% | 100% |
| [2301.00556](https://arxiv.org/abs/2301.00556) | arxiv | biology: populations and evolution | author-year | 57 | 100% | 100% | 59 | 100% → 100% | 100% |
| [PMC10662720](https://pmc.ncbi.nlm.nih.gov/articles/PMC10662720/) | pmc | medicine: general | numbered | 43 | 100% | 100% | 73 | 92% → 92% | 100% |
| [PMC10740308](https://pmc.ncbi.nlm.nih.gov/articles/PMC10740308/) | pmc | medicine: general | numbered | 93 | 98% | 100% | 125 | 95% → 95% | 100% |
| [PMC10685916](https://pmc.ncbi.nlm.nih.gov/articles/PMC10685916/) | pmc | medicine: clinical | numbered | 29 | 100% | 100% | 60 | 43% → 43% | 87% |
| [PMC11421477](https://pmc.ncbi.nlm.nih.gov/articles/PMC11421477/) | pmc | medicine: clinical | numbered | 39 | 95% | 97% | 52 | 75% → 75% | 100% |
| [PMC10796145](https://pmc.ncbi.nlm.nih.gov/articles/PMC10796145/) | pmc | biology: life sciences | author-year | 67 | 99% | 100% | 109 | 92% → 93% | 100% |
| [PMC10686636](https://pmc.ncbi.nlm.nih.gov/articles/PMC10686636/) | pmc | biology: life sciences | numbered | 52 | 100% | 100% | 86 | 100% → 100% | 100% |
| [PMC10752886](https://pmc.ncbi.nlm.nih.gov/articles/PMC10752886/) | pmc | biology: multidisciplinary | numbered | 56 | 100% | 100% | 103 | 72% → 72% | 100% |
| [PMC10781271](https://pmc.ncbi.nlm.nih.gov/articles/PMC10781271/) | pmc | engineering: sensors | numbered | 39 | 100% | 98% | 40 | 95% → 100% | 100% |
| [PMC10731325](https://pmc.ncbi.nlm.nih.gov/articles/PMC10731325/) | pmc | engineering: multidisciplinary | numbered | 67 | 100% | 99% | 93 | 98% → 99% | 100% |
| [PMC10753567](https://pmc.ncbi.nlm.nih.gov/articles/PMC10753567/) | pmc | chemistry | numbered | 130 | 100% | 99% | 163 | 94% → 94% | 89% |
| [PMC10780513](https://pmc.ncbi.nlm.nih.gov/articles/PMC10780513/) | pmc | chemistry | numbered | 115 | 99% | 99% | 152 | 93% → 96% | 100% |
| [PMC10691920](https://pmc.ncbi.nlm.nih.gov/articles/PMC10691920/) | pmc | environmental science | author-year | 46 | 93% | 100% | 56 | 89% → 89% | 100% |
| [PMC10720226](https://pmc.ncbi.nlm.nih.gov/articles/PMC10720226/) | pmc | environmental science | numbered | 90 | 100% | 100% | 159 | 99% → 99% | 100% |
| [PMC11447965](https://pmc.ncbi.nlm.nih.gov/articles/PMC11447965/) | pmc | psychology | author-year | 68 | 94% | 94% | 103 | 85% → 85% | 96% |
| [PMC10853416](https://pmc.ncbi.nlm.nih.gov/articles/PMC10853416/) | pmc | neuroscience | numbered | 95 | 92% | 92% | 108 | 83% → 86% | 100% |

## Fixes from the miss analysis

The misses of 99 further papers from 2024 (the analysis set, round 3 in [`paper_sets/test_set.csv`](paper_sets/test_set.csv):
50 arXiv categories, 49 PMC journals) were classified by [`analyse_misses.py`](../../.claude/skills/improve-extraction/scripts/analyse_misses.py),
and the most common causes fixed. The fixes were built on the analysis set only; the test set was
only measured. The one exception is the last fix, found on the dev set. Each fix is deterministic and
links only on an exact match.

| Fix | Where | Analysis set: citations found | Wrong links | Test set: citations found | Wrong links |
|---|---|---|---|---|---|
| Before (with the answer-key fix below) | | 7,245 | 72 | 2,097 | 53 |
| **Citations in the wrong sentence.** GROBID splits after an abbreviation (`in Refs. \| [51][52]`, `cf. \| [HH92]`): the parts are joined again when the second goes on with a marker or a lower-case word. In papers that place citations after the period (`long time.[8][9] For …`, `died. ⁴ That is`), numbered markers opening a sentence are given the sentence before. "After the period" is decided per paper by majority, so `Lemma [21] Let F …` keeps its marker | `repair_sentence_splits` | +38 | −31 | +29 | −28 |
| **References extracted twice.** GROBID read stat.CO's whole list twice (68 entries, 34 distinct), so every citation matched two references. A repeated raw text now stands for the first entry | `parse_grobid_tei` | +66 | | | |
| **Numbers in parentheses**, `( 15 ,16 )` (Nucleic Acids Res). Four-digit numbers are years, not numbers | `NUMBERED_MARKER_PATTERN` | +33 | | +3 | |
| **APA author lists**, `(Thomas, Parrott, et al., 2018)`, `(Hawke, Bino, & Kingsford, 2021)`: the names in between must be authors too | `AUTHOR_YEAR_CITATION_PATTERN` | +12 | | | |
| **Label styles**, `[HH92]`, `[Abh56]`, `[RSR+19]`: the label isn't in the reference's text, so it is rebuilt from GROBID's authors and year (initials, or a single author's surname start, and the year's last two digits); linked when exactly one reference has it. Labels GROBID didn't tag are found in square brackets in the text | `find_label_reference_ids`, `find_label_citation_markers` | +158 | | +39 | |
| **Two reference lists** (bio-ph: a "References" heading inside the list starts the supplement's, numbered from 1 again): numbered markers stay unlinked, because the list a number refers to isn't known. Gives up 21 right links for 7 wrong ones | `has_second_reference_list` | −21 | −7 | | |
| **Spaces around the plus in labels**, `[VSP + 17]`, as GROBID writes them in GPT-3 and VAE. No such labels in the other two sets; on the dev set +66 citations and no new wrong link | `LABEL_CITATION_PATTERN` | 0 | 0 | 0 | 0 |
| **After** | | **7,531** | **34** | **2,168** | **25** |

| | Papers | Ref. precision | Citation recall before → after | Link precision before → after |
|---|---|---|---|---|
| Dev set | 24 | 97.5% → 97.5% | 87.7% → 91.0% | 99.9% → 99.9% |
| **Test set** (held out) | 30 | 98.3% → 98.4% | **83.5% → 86.5%** | **97.1% → 98.8%** |
| arXiv | 15 | | 76.9% → 81.5% | 99.0% → 99.7% |
| PubMed Central | 15 | | 88.1% → 89.9% | 96.0% → 98.2% |
| Numbered | 18 | | 88.0% → 90.3% | 96.0% → 98.5% |
| Author-year | 10 | | 79.1% → 79.1% | 99.2% → 99.2% |
| Label | 2 | | 56.2% → 86.2% | 100% → 100% |
| **Analysis set** | 99 | 97.0% → 97.7% | **83.4% → 86.7%** | **98.9% → 99.5%** |
| arXiv | 50 | | 78.3% → 83.1% | 98.8% → 99.5% |
| PubMed Central | 49 | | 89.3% → 90.8% | 99.0% → 99.6% |
| Numbered | 64 | | 90.4% → 91.6% | 99.1% → 99.6% |
| Author-year | 32 | | 78.9% → 81.2% | 98.5% → 99.4% |
| Label | 3 | | 41.9% → 69.5% | 100% → 100% |

The sentence repair and the duplicate references are part of parsing GROBID's output, so the
"GROBID" columns in this file include them. Without them, GROBID's own links had 79.7% recall and
99.0% precision on the analysis set, and 82.3% and 97.2% on the test set.

**Answer-key fix:** in LaTeX, a period right before a citation (`upconversion.\cite{zhou} For`,
`Refs.~\cite{x}, we`) is moved after it, as the JATS reader already did. Otherwise the reader
either joined two sentences (no space after the period) or split one at an abbreviation. Almost no
effect on recall (+4 on the test set); on dev, one marker after a period in a paper that otherwise
cites before it now counts as wrong (the third wrong link).

**What is left** on the analysis set (1,504 missed citations, counted per sentence):

| Miss reason | Missed | Before |
|---|---|---|
| `no_marker_nothing_visible`: the citation text is lost in the PDF text | 335 | 371 |
| `marker_not_linked` | 300 | 316 |
| `sentence_not_in_pdf`: mostly answer-key artefacts and lost text | 245 | 300 |
| `citation_in_neighbouring_sentence` | 227 | 367 |
| `reference_not_extracted` | 178 | 176 |
| `linked_to_other_reference` | 96 | 101 |
| `no_marker_numbered`, `no_marker_author_year`, `no_marker_label_style` | 49, 46, 28 | 29, 39, 179 |

The largest single remaining case is superscript numbers that GROBID tags but never links in a paper
(bio-ph, 104 markers): there is no GROBID link to learn the numbers from.

**Labels still unlinked in GPT-3** (recall 65%): 76 of the 165 labels found in its text. For 63 of
them, the reference list prints the label itself (`[KMH + 20] Jared Kaplan, …`), but we only rebuild
labels from GROBID's authors, and GROBID often put the label into the author names (`Jared Kmh + 20]`,
`Sam Kaplan`). Matching the label printed in the reference's raw text should link most of these.

## Failure types (hand-checked)

| Failure | Example | Effect on the verifier |
|---|---|---|
| **Year taken from back-reference pages** | DenseNet, Mask R-CNN, YOLO: `2016. 1, 2, 3, 4, 5, 6` extracted as 2006 (19 references) | Plausible but wrong year. Year-based matching fails silently and gives a false `metadata_mismatch` |
| **Merged references** | BERT: Mikolov 2013 and Mnih & Hinton 2009 as one entry, year 2009. GPT-3: 6 entries merged across `[GSL + 18]`-style labels. Chain-of-thought: Zaremba 2014 and Zelikman 2022 merged | One reference is never checked, and the other carries wrong fields. A silent miss (S3) |
| **Non-references extracted as references** | GPT-3: 21 entries from the appendix. Mask R-CNN: figure labels (`car:1.00 car:0.98 …`). XGBoost: the heading `REFERENCES`. LoRA: an appendix section | Junk sent to the existence check, likely ending as false `not_found` |
| **Missing title** | ResNet: "Maxout networks" stored as `report_type`. ATLAS: 4 `ATLAS Collaboration, Search for …` references with no title. Chain-of-thought: GPT-3's reference (very long author list) | No title to match against the sources. Needs the raw text as fallback |
| **Citation linked to the wrong reference** | RoBERTa, T5: `Yang et al., 2019` → "**Yang** You" / "**Yang** Liu". Chain-of-thought: `Brown et al., 2020` → Kaplan et al. (Brown is 4th author). 30 links | **Silent**: the claim is checked against the wrong paper. Found by the automatic link check; **corrected by our linker** |
| **Disambiguated years not linked** | `Peters et al., 2018a`, `Cho et al. (2014a)`, `Radford et al., b` | Citing sentences missing for those references. **Fixed by our linker** (see above) |
| **Citation labels not recognised** | GPT-3: GROBID misses 168 of 236 citations like `[VSP + 17]` | Most citing sentences missing, **and nothing reports it**: unrecognised markers don't even count as unlinked. **Partly fixed:** labels are found and linked (test set label papers 56% → 86%, GPT-3 29% → 65%); see "Labels still unlinked in GPT-3" |
| **Citations in tables and figures** | 237 of 2,603 citations; Transformer: 18 of 76, 5 references cited only in result tables. GROBID tags none in table cells | No citing sentence; claims made in tables (e.g. scores of other methods) are never checked. **Mostly fixed** by searching table rows and captions (136 links added); citations inside figure images remain |
| **Citation attached to the next sentence** | Test set, BMJ Open and ACS Omega: `… outcomes.⁷ Nonetheless, …`; GROBID ends the sentence at the period, so citation 7 goes with "Nonetheless, …" | **Silent**: the right reference, but the claim checked is the wrong sentence. **Mostly fixed** by the sentence repair; 19 wrong links remain in these two papers, some with other causes |
| **Digits without a Unicode mapping** | Test set, stat.AP: old-style figures (`/two.osf`); every year missing | Nothing linked (0% citation recall), years missing from all references. **Silent** |
| **Two reference lists in one PDF** | Test set, stat.ME: paper and supplement each numbered from 1 | Numbers resolved in the wrong list. **Partly fixed:** numbered markers stay unlinked when a "References" heading separates the lists; without one, nothing detects it |
| **Same author and year, no letter** | Test set, psychology: two "McElroy et al. (2020)" | GROBID guesses; 4 wrong links |
| **Hyphens removed inside words** | "co-adaptation" → "coadaptation" | Title matching (REQ-F-05) must remove hyphens and punctuation before comparing |

One apparent error is a ground-truth artefact: in the ATLAS paper, one `\bibitem` (`mcatnlo`) lists
five MC@NLO papers. GROBID correctly splits them into five references, so they count as one miss and
four extra entries.

## Takeaways

- **Reference lists:** GROBID's output is good. Recall is 95–100% on every paper (99.0% overall),
  and precision is 96–100% except where an appendix follows the references (GPT-3, 87%). It is
  deterministic and takes seconds.
- **Fields:** titles are reliable (97%). Years are mostly right, but the back-reference bug produces
  plausible wrong years. The matcher should not trust GROBID's year alone: check it against the
  raw reference text, or match without the year when the title and authors agree.
- **Citing sentences:** this is the weak part. On the dev set GROBID finds 77% of citations, and 1.5%
  of its links are silently wrong (`Yang et al.` → "Yang You"). Our exact-match linker corrects
  those, links the markers GROBID left unlinked, and finds the ones it left as plain text: 91%
  recall with 99.9% precision.
- **Generalisation:** on the held-out test set across fields, reference extraction holds up (97%
  recall, 98% precision), with 86.5% citation recall and 98.8% link precision. About 1 in 7
  citations is still missed, so the verifier must report a reference without citing sentences as
  such, not as unsupported.
- **Next steps:**
  - Match labels against the label printed in the reference list (`[KMH + 20] Jared Kaplan, …`), see
    "Labels still unlinked in GPT-3".
  - Link superscript numbers when GROBID links none of them in a paper.
  - Report what can't be read: a PDF whose text has no digits, or a paper with no linked citation,
    should be flagged, not silently pass with no citing sentences.
  - Tables: decide how the verifier checks a table citation (a reported number, not a statement),
    using the row and its `table_context`.
  - Run the same evaluation on the #20 pilot set, including non-arXiv papers, whose ground truth
    has to be labelled by hand.
  - Guard against wrong years in matching.
