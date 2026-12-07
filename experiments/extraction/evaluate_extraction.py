# /// script
# requires-python = ">=3.11"
# dependencies = ["requests"]
# ///
"""
Evaluate GROBID reference extraction on a folder of arXiv papers (issue #21).

Expects one folder per paper, outside the repo:

    <papers_folder>/<arxiv_id>/paper.pdf
    <papers_folder>/<arxiv_id>/source/      (unpacked arXiv LaTeX source, for the expected count)

Prints one row per paper and writes, next to each PDF, grobid.tei.xml and grobid_references.json
for checking the extracted references by hand. Run from the repo root with GROBID running:

    uv run experiments/extraction/evaluate_extraction.py ~/diaos-papers
"""

import json
import re
import sys
import time
from dataclasses import asdict
from pathlib import Path

from count_bbl_references import read_bibitem_texts
from extract_with_grobid import ExtractedReference, parse_grobid_tei, request_grobid_tei

LATEX_COMMAND_PATTERN = re.compile(r"\\[a-zA-Z]+")

# An extracted reference matches an expected one when their word sets overlap at least this much
# (Jaccard). Chosen by inspecting the unmatched pairs on the first papers; tune it the same way.
MINIMUM_WORD_OVERLAP = 0.5


def share(matching_count: int, total_count: int) -> str:
    return f"{matching_count / total_count:.0%}" if total_count else "-"


def reference_words(reference_text: str) -> set[str]:
    """
    Lower-case words of 3+ letters, ignoring LaTeX commands and braces. Hyphens are removed
    ("co-adaptation" -> "coadaptation"), because GROBID drops hyphens inside words, and line breaks
    in the PDF split words with "- ".
    """
    text_without_latex_commands = LATEX_COMMAND_PATTERN.sub(" ", reference_text.replace("- ", ""))
    text_without_braces_and_hyphens = re.sub(r"[{}\-]", "", text_without_latex_commands)
    return set(re.findall(r"[a-z]{3,}", text_without_braces_and_hyphens.lower()))


def word_overlap(first_words: set[str], second_words: set[str]) -> float:
    if not first_words or not second_words:
        return 0.0
    return len(first_words & second_words) / len(first_words | second_words)


def match_expected_to_extracted(
    bibitem_text_by_key: dict[str, str], references: list[ExtractedReference]
) -> dict[str, ExtractedReference]:
    """Pair each expected reference with at most one extracted reference, best overlaps first."""
    words_by_key = {key: reference_words(bibitem_text) for key, bibitem_text in bibitem_text_by_key.items()}
    words_by_reference_id = {reference.reference_id: reference_words(reference.raw_text) for reference in references}
    candidate_pairs = sorted(
        (
            (word_overlap(expected_words, words_by_reference_id[reference.reference_id]), key, reference)
            for key, expected_words in words_by_key.items()
            for reference in references
        ),
        key=lambda candidate_pair: candidate_pair[0],
        reverse=True,
    )
    matched_reference_by_key = {}
    matched_reference_ids = set()
    for overlap, key, reference in candidate_pairs:
        if overlap < MINIMUM_WORD_OVERLAP:
            break
        if key not in matched_reference_by_key and reference.reference_id not in matched_reference_ids:
            matched_reference_by_key[key] = reference
            matched_reference_ids.add(reference.reference_id)
    return matched_reference_by_key


def title_is_correct(extracted_title: str | None, expected_bibitem_text: str) -> bool:
    """At least 90% of the extracted title's words occur in the expected reference."""
    title_words = reference_words(extracted_title or "")
    return bool(title_words) and len(title_words & reference_words(expected_bibitem_text)) >= 0.9 * len(title_words)


def year_is_correct(extracted_year: str | None, expected_bibitem_text: str) -> bool:
    return bool(extracted_year) and extracted_year in expected_bibitem_text


def evaluate_paper(paper_folder: Path) -> dict:
    bibitem_text_by_key = read_bibitem_texts(paper_folder / "source")

    start_time = time.monotonic()
    tei_xml = request_grobid_tei(paper_folder / "paper.pdf")
    grobid_seconds = time.monotonic() - start_time

    paper_extraction = parse_grobid_tei(tei_xml)
    references = paper_extraction.references
    matched_reference_by_key = match_expected_to_extracted(bibitem_text_by_key, references)
    matched_reference_ids = {reference.reference_id for reference in matched_reference_by_key.values()}

    (paper_folder / "grobid.tei.xml").write_text(tei_xml)
    (paper_folder / "grobid_references.json").write_text(
        json.dumps(
            {
                "references": [asdict(reference) for reference in references],
                "unlinked_citation_markers": paper_extraction.unlinked_citation_markers,
                # For the hand check: expected references nothing matched (missed or merged),
                # and extracted references that match nothing expected (junk or split).
                "missed_expected_references": {
                    key: " ".join(bibitem_text.split())
                    for key, bibitem_text in bibitem_text_by_key.items()
                    if key not in matched_reference_by_key
                },
                "unmatched_extracted_references": [
                    reference.raw_text for reference in references if reference.reference_id not in matched_reference_ids
                ],
            },
            indent=2,
            ensure_ascii=False,
        )
    )

    return {
        "paper": paper_folder.name,
        "expected_refs": len(bibitem_text_by_key),
        "extracted_refs": len(references),
        "matched_refs": len(matched_reference_by_key),
        "recall": share(len(matched_reference_by_key), len(bibitem_text_by_key)),
        "precision": share(len(matched_reference_by_key), len(references)),
        "title_correct": share(
            sum(
                1
                for key, reference in matched_reference_by_key.items()
                if title_is_correct(reference.title, bibitem_text_by_key[key])
            ),
            len(matched_reference_by_key),
        ),
        "year_correct": share(
            sum(
                1
                for key, reference in matched_reference_by_key.items()
                if year_is_correct(reference.year, bibitem_text_by_key[key])
            ),
            len(matched_reference_by_key),
        ),
        "with_title": share(sum(1 for reference in references if reference.title), len(references)),
        "with_authors": share(sum(1 for reference in references if reference.authors), len(references)),
        "with_year": share(sum(1 for reference in references if reference.year), len(references)),
        "with_doi": share(sum(1 for reference in references if reference.doi), len(references)),
        "with_arxiv_id": share(sum(1 for reference in references if reference.arxiv_id), len(references)),
        "cited_in_text": share(sum(1 for reference in references if reference.citing_sentences), len(references)),
        "unlinked_markers": len(paper_extraction.unlinked_citation_markers),
        "grobid_seconds": round(grobid_seconds, 1),
    }


def print_markdown_table(result_rows: list[dict]) -> None:
    column_names = list(result_rows[0].keys())
    print("| " + " | ".join(column_names) + " |")
    print("|" + "---|" * len(column_names))
    for result_row in result_rows:
        print("| " + " | ".join(str(result_row[column_name]) for column_name in column_names) + " |")


if __name__ == "__main__":
    papers_folder = Path(sys.argv[1]).expanduser()
    paper_folders = sorted(folder for folder in papers_folder.iterdir() if (folder / "paper.pdf").exists())
    print_markdown_table([evaluate_paper(paper_folder) for paper_folder in paper_folders])
