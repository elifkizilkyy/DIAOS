# GROBID reference extraction: results (issue #21)

Run on 2026-12-05 with GROBID 0.9.1 (CRF models, citation consolidation off) on 4 open-access arXiv
papers. How to reproduce: see [README.md](README.md).

## What the columns measure

The columns measure three different steps, so a paper can score 100% on one and less on another.

**1. Reference list: did GROBID split it into the right entries?**
Each expected reference (a `\bibitem` from the paper's LaTeX source) is paired with at most one
extracted entry, the one whose *whole reference text* overlaps most (Jaccard ≥ 0.5 on words, after
removing LaTeX commands, braces and hyphens). The title isn't used for pairing, so an entry counts
as found even if GROBID later parsed its fields wrongly.

- **Expected:** number of references in the LaTeX source.
- **Extracted:** number of entries GROBID returned.
- **Recall:** expected references found ÷ expected. Did it miss any?
- **Precision:** extracted entries that are real references ÷ extracted. Did it invent any?

A merged entry, meaning two references extracted as one, still counts as found for one of the two.
Recall can therefore look high while that entry's fields are wrong. The field columns below catch that.

**2. Fields: within the entries found, are they filled in correctly?** Computed over the matched entries only.

- **Title correct:** at least 90% of the extracted title's words occur in the expected reference.
  An empty title counts as wrong.
- **Year correct:** the extracted year occurs in the expected reference.

**3. Citing sentences: are the citation markers in the text linked to their references?**

- **Cited in text:** share of extracted references with at least one citing sentence. Every entry in
  these bibliographies is cited somewhere, so the target is 100%.

## Citation styles

How citations appear in the text and how the reference list is laid out:

- **numbered:** `[14]` in the text, references numbered 1, 2, 3, …
- **author-year:** `(Peters et al., 2018a)` in the text, references sorted alphabetically.
- **label:** `[BMR+20]`, built from authors' initials and the year.
- **two-column** is a page layout, not a citation style; it's listed because two-column text is
  harder to read from a PDF.

GROBID handles numbered citations best and label styles worst, so the style explains most of the
differences between papers.

## Results

| Paper | Citation style | Expected | Extracted | Recall | Precision | Title correct | Year correct | Cited in text | GROBID time |
|---|---|---|---|---|---|---|---|---|---|
| 1512.03385 ResNet | numbered, two-column | 50 | 50 | 100% | 100% | 96% | 100% | 100% | 2.2 s |
| 1706.03762 Transformer | numbered | 40 | 40 | 100% | 100% | 98% | 100% | 88% | 1.6 s |
| 1810.04805 BERT | author-year | 56 | 55 | 98% | 100% | 98% | 96% | 85% | 2.1 s |
| 2005.14165 GPT-3 | label (`[BMR+20]`), 75 pages | 144 | 158 | 95% | 87% | 95% | 96% | 36% | 4.7 s |

DOIs are almost never extracted, because these papers don't print them. arXiv IDs appear where the
reference prints one (11–42%).

### Paper by paper

**ResNet:** all 50 references found, nothing extra.
- 2 have an empty title. For "Maxout networks", GROBID put the title in the wrong field
  (`report_type`); for the book "A Multigrid Tutorial", it found no title. Both entries still matched
  on authors, year and venue.
- Every reference has a citing sentence.

**Transformer:** all 40 found, nothing extra.
- 1 has an empty title ("Layer normalization").
- 5 have no citing sentence: they're cited only inside result tables, which GROBID doesn't split into sentences.

**BERT:** 55 of 56 found; Mnih & Hinton 2009 was merged into the entry before it (Mikolov 2013).
- Precision is 100% because all 55 extracted entries are real references; the merged one counts as Mikolov's.
- The merge also gave Mikolov the year 2009, and Peters 2018a got no year: 2 of 55 years wrong.
- Citing sentences are missing mainly because markers like "Peters et al., 2018a" weren't linked
  (15 unlinked markers).

**GPT-3:** 137 of 144 found. 6 were merged into neighbours (GROBID ran through a `[GSL + 18]` label
into the next reference); 1 is absent.
- 158 entries extracted, 21 of them junk from the appendix (prompt examples, author contributions):
  precision 137 ÷ 158 = 87%.
- Only 36% of references have a citing sentence: of 234 labels like `[VSP + 17]` in the text, GROBID
  recognised only 69 as citations.

## Failure types (hand-checked)

| Failure | Example | Effect on the verifier |
|---|---|---|
| **Merged references** | BERT: Mikolov 2013 and Mnih & Hinton 2009 extracted as one entry, which got the year 2009. GPT-3: 6 entries merged across `[GSL + 18]`-style labels | One reference is never checked, and the other carries wrong fields. A silent miss (S3) |
| **Non-references extracted as references** | GPT-3: 21 entries from the appendix (prompt examples, author contributions) | Junk sent to the existence check, likely ending as false `not_found` |
| **Missing title** | ResNet: "Maxout networks" stored as `report_type`; the book "A Multigrid Tutorial" got no title | No title to match against the sources. Needs the raw text as fallback |
| **Hyphens removed inside words** | "co-adaptation" → "coadaptation", "Deeply-supervised" → "Deeplysupervised" | Title matching (REQ-F-05) must remove hyphens and punctuation before comparing |
| **Disambiguated years not linked** | BERT: "Peters et al., 2018a" and "Wang et al., 2018b" markers have no target (15 unlinked) | Citing sentences missing for those references |
| **Citation labels not recognised** | GPT-3: 234 labels like `[VSP + 17]` in the text, only 69 recognised as citations | Most citing sentences missing (36% coverage), **and nothing reports it**: unrecognised markers don't even count as unlinked |
| **Citations in tables** | Transformer: 5 references cited only in result tables | No citing sentence (table cells aren't split into sentences) |

## Takeaways

- **Reference lists:** GROBID's output is good. Recall is 95–100%, and so is precision, except where
  an appendix follows the references. Titles and years are correct whenever present. It is
  deterministic and takes seconds.
- **Citing sentences:** this is the weak part. Coverage is fine for numbered and plain author-year
  styles, but poor for label styles like `[BMR+20]` and for `2018a/b` years. It also fails silently.
  A fallback that matches the citation-label text against each reference's label or authors and year
  could close most of this gap.
- **Next steps:**
  - Run the same evaluation on the #20 pilot set, including non-arXiv papers.
  - Then decide whether the citing-sentence gap needs a fallback (rules, or an LLM validated against the PDF text).
