"""
Classify every missed citation and every wrong link of a paper set by its reason (issue #21).

Analysis only: it runs no pipeline code. Run evaluate_extraction.py on the folder first; this script
reads what it saved per paper and compares it with the paper's answer key:

- grobid_references.json: the references with their final citing sentences and markers, the markers
  still unlinked with their sentence, and the wrong links with the stage that made them;
- grobid.tei.xml: only for every sentence and table row in reading order, including those without
  any marker (where GROBID didn't recognise a citation).

One expected citation is a (citing sentence of the answer key, cited key) pair. Its PDF sentence is
the most similar TEI sentence or table row (word similarity as in check_citation_links.py). When none
is similar enough, because the answer key splits sentences differently (a LaTeX sentence with a whole
list in it), its PDF sentences are those lying mostly inside it. The citation is found when one of
its PDF sentences links to the key's reference. Otherwise its reason is the
first of these that applies:

- reference_not_extracted:           the key matched no extracted reference (missed or merged);
- sentence_not_in_pdf:               no PDF sentence matches: GROBID lost the text (footnote, page
                                     layout, math-heavy text), or the answer key has it wrong;
- marker_not_linked:                 the PDF sentence has a marker GROBID found that is still unlinked;
- range_not_expanded:                the PDF sentence has links and a numbered range like [3-7];
- no_marker_label_style:             the text shows a label like [VSP+17] or [GR93, Thm 5] that is
                                     no marker GROBID found;
- no_marker_numbered:                the same for [12] or [3, 5-7];
- no_marker_author_year:             the same for "Name (2020)" or "Name et al., 2020";
- citation_in_neighbouring_sentence: the PDF sentence before or after links to the key (a citation
                                     after the period, which shifts every citation one sentence on,
                                     or a sentence split differently);
- linked_to_other_reference:         the PDF sentence has links, but none to this key;
- no_marker_nothing_visible:         none of the above (superscripts, missing digits, or anything the
                                     checks above don't know yet).

This is stricter than the evaluator's count: a citation GROBID attached to the next sentence counts
as found there (the reference has a citing sentence), but as missed here (the wrong sentence).

Wrong links (the check's "wrong" verdict) get the stage that made them and a reason:
citation_from_neighbouring_sentence when a neighbouring citing sentence of the answer key cites the
linked key, else different_reference.

Paper flags: references_without_years (most extracted references contain no year, e.g. digits the
PDF doesn't map to text) and repeated_references (3+ references extracted twice, e.g. a paper and
its supplement each with a reference list).

Writes miss_analysis/<set>.json (git-ignored) and prints the totals. Run from the repo root:

    uv run --project temporal-worker python .claude/skills/improve-extraction/scripts/analyse_misses.py experiments/extraction/papers/analysis
"""

import json
import re
import sys
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree

from check_citation_links import MINIMUM_SENTENCE_SIMILARITY, check_links, sentence_words, word_similarity
from evaluate_extraction import count_found_citations, match_expected_to_extracted, read_answer_key, share
from src.extraction.grobid_extraction import PLAIN_TEXT_CITATION_PATTERN, TEI, ExtractedReference, element_text, repair_sentence_splits
from fetch_paper_set import EXTRACTION_FOLDER, manifest_rows_by_paper_id

EXAMPLES_PER_REASON = 3
NUMBERED_CITATION_PATTERN, AUTHOR_YEAR_CITATION_PATTERN = (
    re.compile(alternative) for alternative in PLAIN_TEXT_CITATION_PATTERN.pattern.split("|", 1)
)
# Labels of alpha-style bibliographies after an opening bracket: "[VSP+17]", "[GR93, Theorems 5.3]".
# GROBID's text spaces the plus: "[RSR + 19".
LABEL_CITATION_PATTERN = re.compile(r"\[[A-Z][A-Za-z\-]{0,7}(?:\s*\+\s*)?\d{2}[a-z]?(?=[\],;\s])")
NUMBERED_RANGE_PATTERN = re.compile(r"\[[^\]]*\d\s*[–-]\s*\d[^\]]*\]|\d\s*[–-]\s*\d+\s*\]")
# A PDF sentence lies inside an answer-key sentence when this share of its words (at least this many)
# occurs there.
MINIMUM_CONTAINED_WORD_SHARE = 0.8
MINIMUM_CONTAINED_WORDS = 5
YEAR_PATTERN = re.compile(r"(?<!\d)(?:19|20)\d\d(?!\d)")


def pdf_sentences_in_order(tei_xml: str) -> list[str]:
    """
    The TEI's sentences in reading order (captions included), as the pipeline reads them (parts split
    after an abbreviation joined again), then every table row.
    """
    tei_root = ElementTree.fromstring(tei_xml)
    text_by_sentence, _ = repair_sentence_splits(tei_root)
    sentences = list(dict.fromkeys(text_by_sentence.values()))
    table_rows = [
        " | ".join(element_text(cell) for cell in row.iter(f"{TEI}cell"))
        for table_figure in tei_root.iter(f"{TEI}figure")
        if table_figure.get("type") == "table"
        for row in table_figure.iter(f"{TEI}row")
    ]
    return sentences + table_rows


def best_aligned_positions(words: set[str], words_of_candidates: list[set[str]]) -> tuple[list[int], float]:
    """The positions of the most similar candidates (several when they tie) and their similarity."""
    similarities = [word_similarity(words, candidate_words) for candidate_words in words_of_candidates]
    best_similarity = max(similarities, default=0.0)
    return [position for position, similarity in enumerate(similarities) if similarity == best_similarity], best_similarity


def aligned_pdf_positions(answer_key_words: set[str], words_of_pdf_sentences: list[set[str]]) -> tuple[list[int], float]:
    """The PDF sentences of an answer-key sentence (none when it isn't in the PDF) and the best similarity."""
    best_positions, best_similarity = best_aligned_positions(answer_key_words, words_of_pdf_sentences)
    if best_similarity >= MINIMUM_SENTENCE_SIMILARITY:
        return best_positions, best_similarity
    contained_positions = [
        position
        for position, pdf_words in enumerate(words_of_pdf_sentences)
        if len(pdf_words) >= MINIMUM_CONTAINED_WORDS
        and len(pdf_words & answer_key_words) >= MINIMUM_CONTAINED_WORD_SHARE * len(pdf_words)
    ]
    return contained_positions, best_similarity


def miss_reason(
    cited_key: str,
    aligned_positions: list[int],
    reference_id_by_key: dict,
    pdf_sentences: list[str],
    linked_reference_ids_by_sentence: dict[str, set[str]],
    sentences_with_unlinked_marker: set[str],
    marker_texts_by_sentence: dict[str, list[str]],
) -> str | None:
    """None when the citation was found, else the first reason that applies."""
    if cited_key not in reference_id_by_key:
        return "reference_not_extracted"
    if not aligned_positions:
        return "sentence_not_in_pdf"
    reference_id = reference_id_by_key[cited_key]
    aligned_sentences = [pdf_sentences[position] for position in aligned_positions]
    if any(reference_id in linked_reference_ids_by_sentence.get(sentence, set()) for sentence in aligned_sentences):
        return None
    if any(sentence in sentences_with_unlinked_marker for sentence in aligned_sentences):
        return "marker_not_linked"
    has_links = any(linked_reference_ids_by_sentence.get(sentence) for sentence in aligned_sentences)
    if has_links and any(NUMBERED_RANGE_PATTERN.search(sentence) for sentence in aligned_sentences):
        return "range_not_expanded"
    for reason, citation_pattern in (
        ("no_marker_label_style", LABEL_CITATION_PATTERN),
        ("no_marker_numbered", NUMBERED_CITATION_PATTERN),
        ("no_marker_author_year", AUTHOR_YEAR_CITATION_PATTERN),
    ):
        if any(
            not any(citation_match.group() in marker_text for marker_text in marker_texts_by_sentence.get(sentence, []))
            for sentence in aligned_sentences
            for citation_match in citation_pattern.finditer(sentence)
        ):
            return reason
    neighbouring_sentences = [
        pdf_sentences[neighbour_position]
        for position in aligned_positions
        for neighbour_position in (position - 1, position + 1)
        if 0 <= neighbour_position < len(pdf_sentences)
    ]
    if any(reference_id in linked_reference_ids_by_sentence.get(sentence, set()) for sentence in neighbouring_sentences):
        return "citation_in_neighbouring_sentence"
    if has_links:
        return "linked_to_other_reference"
    return "no_marker_nothing_visible"


def analyse_paper(paper_folder: Path, manifest_row: dict) -> dict:
    bibitem_text_by_key, citation_count_by_key, expected_citing_sentences = read_answer_key(paper_folder)
    saved_extraction = json.loads((paper_folder / "grobid_references.json").read_text())
    references = [
        ExtractedReference(**(saved_reference | {"citing_sentences": []}))
        for saved_reference in saved_extraction["references"]
    ]
    final_links = [
        (citing["sentence"], saved_reference["reference_id"])
        for saved_reference in saved_extraction["references"]
        for citing in saved_reference["citing_sentences"]
    ]
    reference_id_by_key = {
        key: reference.reference_id for key, reference in match_expected_to_extracted(bibitem_text_by_key, references).items()
    }
    key_by_reference_id = {reference_id: key for key, reference_id in reference_id_by_key.items()}
    expected_citation_count_by_key = {key: count for key, count in citation_count_by_key.items() if key in bibitem_text_by_key}

    linked_reference_ids_by_sentence = {}
    for sentence, reference_id in final_links:
        linked_reference_ids_by_sentence.setdefault(sentence, set()).add(reference_id)
    unlinked_markers = saved_extraction["unlinked_citation_markers"]
    sentences_with_unlinked_marker = {unlinked_marker["sentence"] for unlinked_marker in unlinked_markers}
    marker_texts_by_sentence = {}
    for marker in [
        *unlinked_markers,
        *(citing for saved_reference in saved_extraction["references"] for citing in saved_reference["citing_sentences"]),
    ]:
        marker_texts_by_sentence.setdefault(marker["sentence"], []).append(marker["marker"])
    pdf_sentences = pdf_sentences_in_order((paper_folder / "grobid.tei.xml").read_text())
    words_of_pdf_sentences = [sentence_words(sentence) for sentence in pdf_sentences]

    miss_reasons = Counter()
    examples = {}
    for expected_sentence in expected_citing_sentences:
        aligned_positions, similarity = aligned_pdf_positions(expected_sentence.words, words_of_pdf_sentences)
        for cited_key in sorted(expected_sentence.cited_keys & set(expected_citation_count_by_key)):
            reason = miss_reason(
                cited_key,
                aligned_positions,
                reference_id_by_key,
                pdf_sentences,
                linked_reference_ids_by_sentence,
                sentences_with_unlinked_marker,
                marker_texts_by_sentence,
            )
            if reason is None:
                continue
            miss_reasons[reason] += 1
            if len(examples.setdefault(reason, [])) < EXAMPLES_PER_REASON:
                examples[reason].append(
                    {
                        "key": cited_key,
                        "answer_key_sentence": expected_sentence.text[:400],
                        "pdf_sentence": pdf_sentences[aligned_positions[0]][:400] if aligned_positions else "",
                        "similarity": round(similarity, 2),
                    }
                )

    unextracted_keys = set(bibitem_text_by_key) - set(reference_id_by_key)
    checked_links = check_links(final_links, key_by_reference_id, unextracted_keys, expected_citing_sentences)
    found_citation_count = sum(
        count_found_citations(checked_links, key_by_reference_id, expected_citation_count_by_key).values()
    )
    expected_words = [expected_sentence.words for expected_sentence in expected_citing_sentences]
    wrong_link_reasons = Counter()
    for wrong_link in saved_extraction["wrong_links"]:
        aligned_positions, _ = best_aligned_positions(sentence_words(wrong_link["sentence"]), expected_words)
        neighbouring_cited_keys = {
            cited_key
            for position in aligned_positions
            for neighbour_position in (position - 1, position + 1)
            if 0 <= neighbour_position < len(expected_citing_sentences)
            for cited_key in expected_citing_sentences[neighbour_position].cited_keys
        }
        reason = (
            "citation_from_neighbouring_sentence"
            if wrong_link["linked_key"] in neighbouring_cited_keys
            else "different_reference"
        )
        wrong_link_reasons[f"{wrong_link['linked_by']}: {reason}"] += 1
        if len(examples.setdefault(f"wrong link: {reason}", [])) < EXAMPLES_PER_REASON:
            examples[f"wrong link: {reason}"].append(
                {
                    "linked_key": wrong_link["linked_key"],
                    "pdf_sentence": wrong_link["sentence"][:400],
                    "answer_key_sentence": expected_citing_sentences[aligned_positions[0]].text[:400],
                    "answer_key_cites": sorted(expected_citing_sentences[aligned_positions[0]].cited_keys),
                    "similarity": wrong_link["similarity"],
                }
            )

    flags = []
    if references and sum(1 for reference in references if not YEAR_PATTERN.search(reference.raw_text)) > len(references) / 2:
        flags.append("references_without_years")
    reference_texts = Counter(" ".join(reference.raw_text.lower().split()) for reference in references)
    if sum(1 for count in reference_texts.values() if count > 1) >= 3:
        flags.append("repeated_references")

    expected_citation_count = sum(expected_citation_count_by_key.values())
    return {
        "paper_id": paper_folder.name,
        "source": manifest_row.get("source", "arxiv"),
        "field": manifest_row.get("field", "dev set"),
        "citation_style": manifest_row.get("citation_style", ""),
        "expected_citations": expected_citation_count,
        "found_citations": found_citation_count,
        "citation_recall": share(found_citation_count, expected_citation_count),
        "missed_citations": sum(miss_reasons.values()),
        "miss_reasons": dict(miss_reasons.most_common()),
        "wrong_links": sum(wrong_link_reasons.values()),
        "wrong_link_reasons": dict(wrong_link_reasons.most_common()),
        "flags": flags,
        "examples": examples,
    }


if __name__ == "__main__":
    papers_folder = Path(sys.argv[1]).expanduser()
    manifest_rows = manifest_rows_by_paper_id()
    paper_analyses = sorted(
        (
            analyse_paper(paper_folder, manifest_rows.get(paper_folder.name, {}))
            for paper_folder in sorted(papers_folder.iterdir())
            if (paper_folder / "grobid_references.json").exists()
        ),
        key=lambda paper_analysis: paper_analysis["missed_citations"],
        reverse=True,
    )
    totals = {
        "papers": len(paper_analyses),
        "expected_citations": sum(paper_analysis["expected_citations"] for paper_analysis in paper_analyses),
        "found_citations": sum(paper_analysis["found_citations"] for paper_analysis in paper_analyses),
        "missed_citations": sum(paper_analysis["missed_citations"] for paper_analysis in paper_analyses),
        "miss_reasons": dict(sum((Counter(paper_analysis["miss_reasons"]) for paper_analysis in paper_analyses), Counter()).most_common()),
        "papers_with_miss_reason": dict(
            Counter(reason for paper_analysis in paper_analyses for reason in paper_analysis["miss_reasons"]).most_common()
        ),
        "wrong_links": sum(paper_analysis["wrong_links"] for paper_analysis in paper_analyses),
        "wrong_link_reasons": dict(
            sum((Counter(paper_analysis["wrong_link_reasons"]) for paper_analysis in paper_analyses), Counter()).most_common()
        ),
        "flags": dict(Counter(flag for paper_analysis in paper_analyses for flag in paper_analysis["flags"]).most_common()),
    }
    output_path = EXTRACTION_FOLDER / "miss_analysis" / f"{papers_folder.name}.json"
    output_path.write_text(json.dumps({"totals": totals, "papers": paper_analyses}, indent=2, ensure_ascii=False))
    print(json.dumps(totals, indent=2))
    print(f"Written to {output_path}")
