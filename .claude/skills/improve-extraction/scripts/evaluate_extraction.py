"""
Evaluate GROBID reference extraction on a folder of arXiv papers (issue #21).

Expects one folder per paper, in the git-ignored experiments/extraction/papers/<set>/:

    <papers_folder>/<arxiv_id>/paper.pdf
    <papers_folder>/<arxiv_id>/source/      (unpacked arXiv LaTeX source, the answer key)
or, for a PubMed Central paper (the test set in papers/test/):
    <papers_folder>/<pmcid>/article.xml     (the publisher's JATS XML, the answer key)

Prints one row per paper, then the totals per stage (overall, per source, per citation style), and
writes, next to each PDF, grobid.tei.xml and grobid_references.json for checking the extracted
references by hand. Run from the repo root with GROBID running:

    uv run --project temporal-worker python .claude/skills/improve-extraction/scripts/evaluate_extraction.py experiments/extraction/papers/dev

With --reuse-tei, a paper's saved grobid.tei.xml is used instead of calling GROBID: the way to
measure a change to the parsing or linking in seconds. GROBID's output doesn't change between runs.
"""

import json
import re
import sys
import time
from collections import Counter, defaultdict
from dataclasses import asdict
from pathlib import Path

from check_citation_links import CheckedLink, ExpectedCitingSentence, check_links, read_latex_citing_sentences
from fetch_paper_set import manifest_rows_by_paper_id
from count_bbl_references import read_bibitem_texts
from count_latex_citations import count_citations_by_key
from read_jats_ground_truth import read_jats_ground_truth
from src.extraction.grobid_extraction import (
    ExtractedReference,
    PaperExtraction,
    find_figure_and_table_citation_markers,
    find_label_citation_markers,
    parse_grobid_tei,
    request_grobid_tei,
)
from src.extraction.citation_linking import correct_grobid_author_year_links, link_unlinked_citation_markers

LATEX_COMMAND_PATTERN = re.compile(r"\\[a-zA-Z]+")
# Parts of a .bbl entry the PDF doesn't print: a link's target (\href{https://ui.adsabs...}{667, L1}
# shows "667, L1"; MNRAS's \mn@doi [A{\&}A] {10.1051/...} shows "A&A") and the field names of
# \bibinfo{author}{J.~Bascompte} (elsarticle styles).
UNPRINTED_LATEX_PATTERN = re.compile(r"\\href\s*\{[^}]*\}|\\mn@doi\s*|(?<=\])\s*\{10\.[^}]*\}|\\bibinfo\s*\{[^}]*\}")

# An extracted reference matches an expected one when their word sets overlap at least this much
# (Jaccard). Chosen by inspecting the unmatched pairs on the first papers; tune it the same way.
MINIMUM_WORD_OVERLAP = 0.5

# The four stages that produce links (see experiments/glossary.md); each is measured on its own.
STAGES = ("grobid", "corrected", "linked", "final")


def share(matching_count: int, total_count: int) -> str:
    return f"{matching_count / total_count:.0%}" if total_count else "-"


def reference_words(reference_text: str) -> set[str]:
    """
    Lower-case words of 3+ letters, ignoring LaTeX commands and braces. Hyphens are removed
    ("co-adaptation" -> "coadaptation"), because GROBID drops hyphens inside words, and line breaks
    in the PDF split words with "- ". What the PDF doesn't print is left out. Years count too:
    references without a title ("Arzoumanian D., et al., 2011, A&A, 529, L6", common in astrophysics
    and physics) often differ in little else. Other numbers don't: page ranges glue together once
    hyphens are removed, and DOIs are printed by some publishers only.
    """
    printed_text = UNPRINTED_LATEX_PATTERN.sub(" ", reference_text)
    text_without_latex_commands = LATEX_COMMAND_PATTERN.sub(" ", printed_text.replace("- ", ""))
    text_without_braces_and_hyphens = re.sub(r"[{}\-]", "", text_without_latex_commands)
    return set(re.findall(r"[a-z]{3,}|(?<!\d)(?:19|20)\d\d(?!\d)", text_without_braces_and_hyphens.lower()))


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


def current_links(paper_extraction: PaperExtraction) -> list[tuple[str, str]]:
    """Every (citing sentence, reference id) link the citation markers hold right now."""
    return [
        (citation_marker.sentence, reference_id)
        for citation_marker in paper_extraction.citation_markers
        for reference_id in citation_marker.reference_ids
    ]


def count_found_citations(
    checked_links: list[CheckedLink],
    key_by_reference_id: dict[str, str],
    expected_citation_count_by_key: dict[str, int],
) -> dict[str, int]:
    """
    Per cited key, the sentences linked to its reference, capped at its number of citations. Links the
    check found wrong (or to merged entries) don't count; uncheckable ones do, as most are right.
    Sentences, not markers, are counted, so a reference cited twice in one sentence can be found at
    most once; the cap keeps extra sentences from making up for missed ones elsewhere.
    """
    linked_sentences_by_key = defaultdict(set)
    for checked_link in checked_links:
        if checked_link.verdict in ("correct", "uncheckable") and checked_link.reference_id in key_by_reference_id:
            linked_sentences_by_key[key_by_reference_id[checked_link.reference_id]].add(checked_link.sentence)
    return {
        key: min(len(linked_sentences_by_key[key]), expected_citation_count)
        for key, expected_citation_count in expected_citation_count_by_key.items()
    }


def link_precision(checked_links: list[CheckedLink]) -> str:
    """Correct links among the checkable ones (correct or wrong); merged and uncheckable are left out."""
    correct_link_count = sum(1 for checked_link in checked_links if checked_link.verdict == "correct")
    wrong_link_count = sum(1 for checked_link in checked_links if checked_link.verdict == "wrong")
    return share(correct_link_count, correct_link_count + wrong_link_count)


def read_answer_key(paper_folder: Path) -> tuple[dict[str, str], dict[str, int], list[ExpectedCitingSentence]]:
    """
    Expected reference text by key, citation count by key and the citing sentences, from the JATS XML
    of a PubMed Central paper or from the LaTeX source of an arXiv paper.
    """
    if (paper_folder / "article.xml").exists():
        return read_jats_ground_truth(paper_folder / "article.xml")
    source_folder = paper_folder / "source"
    return (
        read_bibitem_texts(source_folder),
        count_citations_by_key(source_folder),
        read_latex_citing_sentences(source_folder),
    )


def evaluate_paper(paper_folder: Path, reuse_tei: bool) -> tuple[dict, dict]:
    """The paper's table row, and the counts the totals are summed from."""
    bibitem_text_by_key, citation_count_by_key, expected_citing_sentences = read_answer_key(paper_folder)

    saved_tei_path = paper_folder / "grobid.tei.xml"
    start_time = time.monotonic()
    tei_xml = saved_tei_path.read_text() if reuse_tei and saved_tei_path.exists() else request_grobid_tei(paper_folder / "paper.pdf")
    grobid_seconds = time.monotonic() - start_time

    paper_extraction = parse_grobid_tei(tei_xml)
    references = paper_extraction.references
    matched_reference_by_key = match_expected_to_extracted(bibitem_text_by_key, references)
    matched_reference_ids = {reference.reference_id for reference in matched_reference_by_key.values()}

    # Citation ground truth: how often the LaTeX source cites each expected reference.
    expected_citation_count_by_key = {
        key: citation_count
        for key, citation_count in citation_count_by_key.items()
        if key in bibitem_text_by_key
    }
    expected_citation_total = sum(expected_citation_count_by_key.values())

    # Four stages: GROBID's own links; after correcting its author-year links; after also linking the
    # markers it left unlinked; after also linking the markers it left as plain text (in tables and
    # captions, and label citations in the text). Each
    # link is checked against the LaTeX source: does the sentence really cite that reference?
    grobid_unlinked_marker_count = len(paper_extraction.unlinked_citation_markers())
    grobid_links = current_links(paper_extraction)
    corrected_links = correct_grobid_author_year_links(paper_extraction)
    links_after_correction = current_links(paper_extraction)
    added_links = link_unlinked_citation_markers(paper_extraction)
    links_after_linking = current_links(paper_extraction)
    unlinked_markers_after_linking = paper_extraction.unlinked_citation_markers()
    plain_text_markers = find_figure_and_table_citation_markers(tei_xml) + find_label_citation_markers(tei_xml)
    paper_extraction.citation_markers.extend(plain_text_markers)
    plain_text_links = link_unlinked_citation_markers(paper_extraction)
    final_links = current_links(paper_extraction)

    key_by_reference_id = {reference.reference_id: key for key, reference in matched_reference_by_key.items()}
    unextracted_keys = set(bibitem_text_by_key) - set(matched_reference_by_key)
    checked_links_by_stage = {
        stage: check_links(links, key_by_reference_id, unextracted_keys, expected_citing_sentences)
        for stage, links in zip(STAGES, (grobid_links, links_after_correction, links_after_linking, final_links))
    }
    found_citation_count_by_stage = {
        stage: count_found_citations(checked_links, key_by_reference_id, expected_citation_count_by_key)
        for stage, checked_links in checked_links_by_stage.items()
    }
    found_citation_count_by_key = found_citation_count_by_stage["final"]
    links_by_grobid = set(grobid_links)
    links_by_correction = set(links_after_correction) - links_by_grobid
    links_by_linker = set(links_after_linking) - links_by_grobid - links_by_correction

    (paper_folder / "grobid.tei.xml").write_text(tei_xml)
    (paper_folder / "grobid_references.json").write_text(
        json.dumps(
            {
                # Each reference with its final citing sentences, and the marker that cites it in each.
                "references": [
                    asdict(reference)
                    | {
                        "citing_sentences": [
                            {"marker": citation_marker.text, "sentence": citation_marker.sentence}
                            for citation_marker in paper_extraction.citation_markers
                            if reference.reference_id in citation_marker.reference_ids
                        ]
                    }
                    for reference in references
                ],
                # The markers still unlinked after every stage, with their sentence (a table row for a table).
                "unlinked_citation_markers": [
                    {"marker": citation_marker.text, "sentence": citation_marker.sentence, "location": citation_marker.location}
                    for citation_marker in paper_extraction.unlinked_citation_markers()
                ],
                # For the hand check: every GROBID link we corrected, and every link the linker added.
                "corrected_links": [asdict(corrected_link) for corrected_link in corrected_links],
                "added_links": [asdict(added_link) for added_link in added_links],
                # Plain-text markers (tables, captions, labels in the text), linked or not, with the table context.
                "plain_text_citation_markers": [
                    asdict(citation_marker) for citation_marker in plain_text_markers
                ],
                # For the hand check of link precision: final links whose sentence cites another reference.
                "wrong_links": [
                    {
                        "linked_by": "grobid"
                        if (checked_link.sentence, checked_link.reference_id) in links_by_grobid
                        else "correction"
                        if (checked_link.sentence, checked_link.reference_id) in links_by_correction
                        else "linker"
                        if (checked_link.sentence, checked_link.reference_id) in links_by_linker
                        else "plain_text_markers",
                        "linked_key": key_by_reference_id[checked_link.reference_id],
                        **asdict(checked_link),
                    }
                    for checked_link in checked_links_by_stage["final"]
                    if checked_link.verdict == "wrong"
                ],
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
                # Expected references with fewer citing sentences found than citations in the source.
                "references_with_missed_citations": {
                    key: {"cited_in_source": expected_citation_count, "found": found_citation_count_by_key[key]}
                    for key, expected_citation_count in expected_citation_count_by_key.items()
                    if found_citation_count_by_key[key] < expected_citation_count
                },
            },
            indent=2,
            ensure_ascii=False,
        )
    )

    counts = {
        "papers": 1,
        "expected_refs": len(bibitem_text_by_key),
        "matched_refs": len(matched_reference_by_key),
        "extracted_refs": len(references),
        "expected_citations": expected_citation_total,
        **{
            f"{stage}_found": sum(found_citation_count_by_stage[stage].values())
            for stage in checked_links_by_stage
        },
        **{
            f"{stage}_{verdict}": sum(1 for checked_link in checked_links_by_stage[stage] if checked_link.verdict == verdict)
            for stage in checked_links_by_stage
            for verdict in ("correct", "wrong", "uncheckable")
        },
    }
    result_row = {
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
        "expected_citations": expected_citation_total,
        **{
            f"citation_recall_{stage}": share(sum(found_citation_count_by_stage[stage].values()), expected_citation_total)
            for stage in checked_links_by_stage
        },
        **{f"link_precision_{stage}": link_precision(checked_links_by_stage[stage]) for stage in checked_links_by_stage},
        "cited_refs_with_sentence": share(
            sum(1 for found_citation_count in found_citation_count_by_key.values() if found_citation_count),
            len(expected_citation_count_by_key),
        ),
        "unlinked_markers": f"{grobid_unlinked_marker_count} -> {len(unlinked_markers_after_linking)}",
        "links_corrected": len(corrected_links),
        "links_added": len(added_links),
        "plain_text_markers_linked": f"{sum(1 for marker in plain_text_markers if marker.reference_ids)}"
        f"/{len(plain_text_markers)}",
        "plain_text_links": len(plain_text_links),
        "wrong_links": " -> ".join(
            str(sum(1 for checked_link in checked_links_by_stage[stage] if checked_link.verdict == "wrong"))
            for stage in checked_links_by_stage
        ),
        "uncheckable_links": share(
            sum(1 for checked_link in checked_links_by_stage["final"] if checked_link.verdict == "uncheckable"),
            len(checked_links_by_stage["final"]),
        ),
        "grobid_seconds": round(grobid_seconds, 1),
    }
    return result_row, counts


def print_markdown_table(result_rows: list[dict]) -> None:
    column_names = list(result_rows[0].keys())
    print("| " + " | ".join(column_names) + " |")
    print("|" + "---|" * len(column_names))
    for result_row in result_rows:
        print("| " + " | ".join(str(result_row[column_name]) for column_name in column_names) + " |")


def print_totals(counts_by_group: dict[str, Counter]) -> None:
    """Reference recall and precision, and per stage citation recall and link precision, per group."""
    for group, counts in sorted(counts_by_group.items()):
        print(
            f"\n{group}: {counts['papers']} papers, references {counts['matched_refs']}/{counts['expected_refs']}"
            f" found ({share(counts['matched_refs'], counts['expected_refs'])}),"
            f" precision {share(counts['matched_refs'], counts['extracted_refs'])}"
        )
        for stage in STAGES:
            checked_count = counts[f"{stage}_correct"] + counts[f"{stage}_wrong"]
            print(
                f"  {stage:9} citation recall {counts[f'{stage}_found']}/{counts['expected_citations']}"
                f" = {counts[f'{stage}_found'] / counts['expected_citations']:.1%},"
                f"  link precision {counts[f'{stage}_correct']}/{checked_count}"
                f" = {counts[f'{stage}_correct'] / checked_count:.1%},"
                f"  wrong {counts[f'{stage}_wrong']}, uncheckable {counts[f'{stage}_uncheckable']}"
            )


if __name__ == "__main__":
    papers_folder = Path(sys.argv[1]).expanduser()
    reuse_tei = "--reuse-tei" in sys.argv[2:]
    manifest_rows = manifest_rows_by_paper_id()
    paper_folders = sorted(folder for folder in papers_folder.iterdir() if (folder / "paper.pdf").exists())
    result_rows = []
    counts_by_group = defaultdict(Counter)
    for paper_folder in paper_folders:
        result_row, counts = evaluate_paper(paper_folder, reuse_tei)
        result_rows.append(result_row)
        # Papers without a manifest row (the dev set) are arXiv papers of unrecorded style.
        manifest_row = manifest_rows.get(paper_folder.name, {})
        for group in ("all", f"source: {manifest_row.get('source', 'arxiv')}", f"style: {manifest_row.get('citation_style', 'not recorded')}"):
            counts_by_group[group].update(counts)
    print_markdown_table(result_rows)
    print_totals(counts_by_group)
