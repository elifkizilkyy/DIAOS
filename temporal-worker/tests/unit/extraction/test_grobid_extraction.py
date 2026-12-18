"""Parsing GROBID's TEI: sentence repair, references extracted twice, plain-text label markers."""

import pytest
import requests

import src.extraction
from src.extraction.grobid_extraction import (
    NUMBERED_MARKER_PATTERN,
    find_label_citation_markers,
    parse_grobid_tei,
    request_grobid_tei,
)


def tei_document(paragraphs: list[str], raw_references: list[str]) -> str:
    """A minimal GROBID TEI document: body paragraphs (of <s> elements) and a reference list."""
    body = "".join(f"<p>{paragraph}</p>" for paragraph in paragraphs)
    reference_list = "".join(
        f'<biblStruct xml:id="b{position}"><note type="raw_reference">{raw_reference}</note></biblStruct>'
        for position, raw_reference in enumerate(raw_references)
    )
    return (
        '<TEI xmlns="http://www.tei-c.org/ns/1.0"><text>'
        f"<body><div>{body}</div></body>"
        f"<back><div><listBibl>{reference_list}</listBibl></div></back>"
        "</text></TEI>"
    )


def marker(number: int) -> str:
    return f'<ref type="bibr" target="#b{number - 1}">[{number}]</ref>'


def sentence_of_marker(tei_xml: str, marker_text: str) -> str:
    paper_extraction = parse_grobid_tei(tei_xml)
    return next(
        citation_marker.sentence
        for citation_marker in paper_extraction.citation_markers
        if citation_marker.text == marker_text
    )


class TestSentenceRepair:
    def test_parts_split_after_refs_are_joined(self):
        tei_xml = tei_document(
            [f"<s>This was computed in Refs.</s><s>{marker(1)}, which we follow.</s>"],
            ["Smith, A. Paper one. 2020."],
        )
        assert (
            sentence_of_marker(tei_xml, "[1]")
            == "This was computed in Refs. [1], which we follow."
        )

    def test_citation_after_the_period_goes_to_the_sentence_before(self):
        tei_xml = tei_document(
            [
                f"<s>Triplets live long.</s><s>{marker(1)}{marker(2)} For this to work, we need more.</s>"
            ],
            ["Smith, A. Paper one. 2020.", "Jones, B. Paper two. 2021."],
        )
        assert sentence_of_marker(tei_xml, "[1]") == "Triplets live long."
        assert sentence_of_marker(tei_xml, "[2]") == "Triplets live long."

    def test_paper_citing_before_the_period_keeps_a_sentence_opening_citation(self):
        # "Lemma [2] Let F ...": this paper ends sentences with "[1].", so it cites before the period.
        tei_xml = tei_document(
            [
                f"<s>This is a known result {marker(1)}.</s>"
                f"<s>{marker(2)} Let F be a map between manifolds.</s>"
            ],
            ["Smith, A. Paper one. 2020.", "Jones, B. Paper two. 2021."],
        )
        assert (
            sentence_of_marker(tei_xml, "[2]")
            == "[2] Let F be a map between manifolds."
        )

    def test_sentence_opening_citation_going_on_in_lower_case_stays(self):
        tei_xml = tei_document(
            [f"<s>Many methods exist.</s><s>{marker(1)} showed that it works.</s>"],
            ["Smith, A. Paper one. 2020."],
        )
        assert sentence_of_marker(tei_xml, "[1]") == "[1] showed that it works."


def test_reference_extracted_twice_stands_for_the_first():
    tei_xml = tei_document(
        ['<s>As shown before <ref type="bibr" target="#b1">(Smith, 2020)</ref>.</s>'],
        ["Smith, A. (2020). Paper one.", "Smith, A. (2020). Paper one."],
    )
    paper_extraction = parse_grobid_tei(tei_xml)
    assert [reference.reference_id for reference in paper_extraction.references] == [
        "b0"
    ]
    assert paper_extraction.citation_markers[0].reference_ids == ["b0"]


def test_numbered_marker_pattern_accepts_parentheses_but_not_years():
    assert NUMBERED_MARKER_PATTERN.match("( 15 ,16 )")
    assert NUMBERED_MARKER_PATTERN.match("[3–5]")
    assert not NUMBERED_MARKER_PATTERN.match("(2020)")


def test_untagged_label_citations_are_found_in_brackets():
    tei_xml = tei_document(
        ["<s>This follows from [HH92, Hoc94] and [GR93, Theorem 4.2].</s>"],
        ["Hochster, M. and Huneke, C. Tight closure. 1992."],
    )
    labels = [
        citation_marker.text for citation_marker in find_label_citation_markers(tei_xml)
    ]
    assert labels == ["HH92", "Hoc94", "GR93"]


def test_untagged_labels_with_spaces_around_the_plus_are_found():
    tei_xml = tei_document(
        ["<s>Larger models [VSP + 17, MPL19] help, see [Table 12].</s>"],
        ["Vaswani, A. et al. Attention is all you need. 2017."],
    )
    labels = [
        citation_marker.text for citation_marker in find_label_citation_markers(tei_xml)
    ]
    assert labels == ["VSP + 17", "MPL19"]


def test_grobid_error_raises(monkeypatch, tmp_path):
    pdf_path = tmp_path / "paper.pdf"
    pdf_path.write_bytes(b"%PDF-1.4")
    requested_urls = []

    def failing_post(url, **_):
        requested_urls.append(url)
        response = requests.Response()
        response.status_code = 503
        return response

    monkeypatch.setenv("GROBID_URL", "http://grobid:8070")
    monkeypatch.setattr(requests, "post", failing_post)
    with pytest.raises(requests.HTTPError):
        request_grobid_tei(pdf_path)
    assert requested_urls == ["http://grobid:8070/api/processFulltextDocument"]


def test_extract_references_and_citations_runs_all_stages(monkeypatch, tmp_path):
    # GROBID left both markers unlinked: the linker links the author-year one, and the table
    # search finds nothing here.
    tei_xml = tei_document(
        [
            '<s>As shown by <ref type="bibr">Smith et al. (2020a)</ref>, it works.</s>'
            '<s>It is fast <ref type="bibr">(Jones and Lee, 2021)</ref>.</s>'
        ],
        [
            "Smith, A., Brown, C., and Green, D. 2020a. Paper one.",
            "Jones, B. and Lee, E. 2021. Paper two.",
        ],
    )
    monkeypatch.setattr(src.extraction, "request_grobid_tei", lambda pdf_path: tei_xml)
    paper_extraction = src.extraction.extract_references_and_citations(
        tmp_path / "paper.pdf"
    )
    assert [
        citation_marker.reference_ids
        for citation_marker in paper_extraction.citation_markers
    ] == [
        ["b0"],
        ["b1"],
    ]
