"""
Parse GROBID's output into a paper's references and the citation markers citing them (issue #21).

GROBID turns the PDF into TEI XML: the reference list as <biblStruct> entries, and the body text split
into sentences (<s>) where each citation marker is a <ref type="bibr" target="#b12"> pointing to its
reference. Citation consolidation (looking references up online) is switched off, so the result is
pure extraction from the PDF.

Figures and tables are <figure> and <figure type="table"> elements: a caption (<figDesc>, split into
sentences) and, for tables, the cells (<table><row><cell>). GROBID tags almost no citation markers
there: `ByteNet [18]` in a table cell is plain text. `find_figure_and_table_citation_markers` finds
them with a pattern; they start unlinked, and the linker links them like any other marker. The same
goes for label citations GROBID didn't tag in the text ("[HH92, Hoc94]"): `find_label_citation_markers`.

GROBID splits a sentence wrongly in two places, and its markers then sit in the wrong sentence:
- after an abbreviation ("Following Refs. | [56,58], we take ...", "cf. | [HH92]"): when the second part
  goes on (a marker or a lower-case word), the two parts are joined again;
- before a citation placed after the period ("long time.[8][9] For ..."), in papers that cite this
  way: numbered markers opening a sentence are given the sentence before.
"""

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree

import requests

# The GROBID service: the `grobid` container in docker-compose, or one run by hand on port 8070.
DEFAULT_GROBID_URL = "http://localhost:8070"
GROBID_TIMEOUT_SECONDS = 300

TEI = "{http://www.tei-c.org/ns/1.0}"
XML_ID = "{http://www.w3.org/XML/1998/namespace}id"

# A numbered marker: "[8]", "[7,", "105]", "4,5", "(15, 16)". No four-digit numbers, which are years.
NUMBERED_MARKER_PATTERN = re.compile(r"^(?!.*\d{4})[\[\]()\d\s,–-]+$")
# One label citation (alpha styles): "Abh56", "HH92", "BEAEO20", "And18a", "RSR+19".
LABEL_CITATION_PATTERN = re.compile(
    r"(?<![A-Za-z\d])(?P<letters>[A-Z][A-Za-z]{0,7})(?P<more_authors>\s*\+\s*)?(?P<year>\d{2})[a-z]?(?![A-Za-z\d])"
)
# Text in square brackets: "[HH92, Hoc94]", "[GR93, Theorem 4.2]".
BRACKETED_TEXT_PATTERN = re.compile(r"\[([^\[\]]{1,200})\]")
# What may stand between the markers at the start of a sentence: "[8][9]", "4, 5", "[3]-[5]".
TEXT_BETWEEN_MARKERS_PATTERN = re.compile(r"^[\s,;–-]*$")
# Abbreviations GROBID ends a sentence at although it goes on: "found in Refs. | [51]", "cf. | [HH92]",
# "(e.g. | adjust the ...)".
ABBREVIATION_AT_END_PATTERN = re.compile(r"\b(?:Refs?|cf|e\.g|i\.e|et al)\.$")

# A citation marker in plain text: numbered `[18]`, `[57, 58]`, `[3-5]`, or author-year with a year,
# `Wu et al. (2016)`, `Roy and Roth, 2015`, `Liu et al., 2019b,a`.
PLAIN_TEXT_CITATION_PATTERN = re.compile(
    r"\[\d+(?:\s*[,–-]\s*\d+)*\]"
    r"|[A-Z][^\s,;()&\[\]]*(?:\s+(?:and|&)\s+[A-Z][^\s,;()&\[\]]*)?(?:\s+et\s+al\.?)?[\s,(]*(?:19|20)\d\d[a-z]?(?:,[a-z])*"
)


@dataclass
class ExtractedReference:
    reference_id: str
    raw_text: str
    title: str | None
    authors: list[str]
    year: str | None
    doi: str | None
    arxiv_id: str | None
    citing_sentences: list[str] = field(default_factory=list)


@dataclass
class CitationMarker:
    text: str
    # For a table citation: the row, cells joined by " | ".
    sentence: str
    # The references the marker points to; empty when GROBID found the marker but could not link it.
    reference_ids: list[str]
    location: str = "text"  # "text", "caption" or "table"
    # For a table citation, what the row's numbers mean: "Table 2: <caption> | <first row, the header>".
    table_context: str | None = None


@dataclass
class PaperExtraction:
    references: list[ExtractedReference]
    citation_markers: list[CitationMarker]

    def unlinked_citation_markers(self) -> list[CitationMarker]:
        return [
            citation_marker
            for citation_marker in self.citation_markers
            if not citation_marker.reference_ids
        ]


def request_grobid_tei(pdf_path: Path) -> str:
    """Send the PDF to GROBID and return its TEI XML. Raises on HTTP errors."""
    with pdf_path.open("rb") as pdf_file:
        grobid_response = requests.post(
            os.environ.get("GROBID_URL", DEFAULT_GROBID_URL)
            + "/api/processFulltextDocument",
            files={"input": pdf_file},
            data={
                "consolidateCitations": "0",
                "consolidateHeader": "0",
                "includeRawCitations": "1",
                "segmentSentences": "1",
            },
            timeout=GROBID_TIMEOUT_SECONDS,
        )
    grobid_response.raise_for_status()
    return grobid_response.text


def parse_grobid_tei(tei_xml: str) -> PaperExtraction:
    tei_root = ElementTree.fromstring(tei_xml)
    # A reference whose raw text repeats an earlier one is the same reference, extracted twice (GROBID
    # sometimes reads the whole list twice). Its id stands for the first, so a citation isn't ambiguous.
    references_by_id = {}
    reference_by_raw_text = {}
    for bibl_struct in tei_root.iter(f"{TEI}biblStruct"):
        if not bibl_struct.get(XML_ID):
            continue  # the paper's own header is a biblStruct without an id
        reference = parse_bibl_struct(bibl_struct)
        if reference.raw_text in reference_by_raw_text:
            references_by_id[reference.reference_id] = reference_by_raw_text[
                reference.raw_text
            ]
            continue
        references_by_id[reference.reference_id] = reference
        if reference.raw_text:
            reference_by_raw_text[reference.raw_text] = reference
    references = [
        reference
        for reference_id, reference in references_by_id.items()
        if reference.reference_id == reference_id
    ]

    caption_sentences = set(caption_sentences_in(tei_root))
    sentences = list(tei_root.find(f"{TEI}text").iter(f"{TEI}s"))
    text_by_sentence, previous_sentence_by_marker = repair_sentence_splits(tei_root)

    citation_markers = []
    for sentence in sentences:
        for marker_element in sentence.iter(f"{TEI}ref"):
            if marker_element.get("type") != "bibr":
                continue
            sentence_text = text_by_sentence[
                previous_sentence_by_marker.get(marker_element, sentence)
            ]
            cited_reference = references_by_id.get(
                marker_element.get("target", "").removeprefix("#")
            )
            citation_markers.append(
                CitationMarker(
                    text=element_text(marker_element),
                    sentence=sentence_text,
                    reference_ids=(
                        [cited_reference.reference_id] if cited_reference else []
                    ),
                    location="caption" if sentence in caption_sentences else "text",
                )
            )
            if (
                cited_reference
                and sentence_text not in cited_reference.citing_sentences
            ):
                cited_reference.citing_sentences.append(sentence_text)

    return PaperExtraction(references, citation_markers)


def repair_sentence_splits(
    tei_root: ElementTree.Element,
) -> tuple[
    dict[ElementTree.Element, str], dict[ElementTree.Element, ElementTree.Element]
]:
    """
    The text of each sentence, with the parts GROBID split after an abbreviation joined again, and the numbered
    markers that open a sentence but belong to the sentence before (citation after the period).
    """
    sentences = list(tei_root.find(f"{TEI}text").iter(f"{TEI}s"))
    parent_by_element = {
        child: parent for parent in tei_root.iter() for child in parent
    }
    paper_places_citations_after_period = places_citations_after_period(sentences)
    text_by_sentence = {sentence: element_text(sentence) for sentence in sentences}
    previous_sentence_by_marker = {}
    for previous_sentence, sentence in zip(sentences, sentences[1:]):
        if parent_by_element[previous_sentence] is not parent_by_element[sentence]:
            continue
        opens_with_marker = (
            not (sentence.text or "").strip()
            and len(sentence) > 0
            and is_citation_marker(sentence[0])
        )
        goes_on = opens_with_marker or text_by_sentence[sentence][:1].islower()
        leading_markers = leading_numbered_markers(sentence)
        if goes_on and ABBREVIATION_AT_END_PATTERN.search(
            text_by_sentence[previous_sentence]
        ):
            merged_text = (
                text_by_sentence[previous_sentence] + " " + text_by_sentence[sentence]
            )
            text_by_sentence[previous_sentence] = text_by_sentence[sentence] = (
                merged_text
            )
        elif (
            leading_markers
            and paper_places_citations_after_period
            and not text_after_markers(sentence, leading_markers)[:1].islower()
        ):
            for marker_element in leading_markers:
                previous_sentence_by_marker[marker_element] = previous_sentence
    return text_by_sentence, previous_sentence_by_marker


def is_citation_marker(element: ElementTree.Element) -> bool:
    return element.tag == f"{TEI}ref" and element.get("type") == "bibr"


def is_numbered_marker(element: ElementTree.Element) -> bool:
    return (
        is_citation_marker(element)
        and NUMBERED_MARKER_PATTERN.match(element_text(element)) is not None
    )


def leading_numbered_markers(
    sentence: ElementTree.Element,
) -> list[ElementTree.Element]:
    """The numbered markers the sentence opens with: "[8][9] For ...", "4,5 In ...", "[56,58], we ..."."""
    if (sentence.text or "").strip():
        return []
    leading_markers = []
    for child in sentence:
        if not is_numbered_marker(child):
            break
        leading_markers.append(child)
        if not TEXT_BETWEEN_MARKERS_PATTERN.match(child.tail or ""):
            break
    return leading_markers


def text_after_markers(
    sentence: ElementTree.Element, leading_markers: list[ElementTree.Element]
) -> str:
    remaining_text = element_text(sentence)
    for marker_element in leading_markers:
        remaining_text = remaining_text.removeprefix(
            element_text(marker_element)
        ).lstrip(" ,;–-")
    return remaining_text


def places_citations_after_period(sentences: list[ElementTree.Element]) -> bool:
    """
    Whether the paper puts citations after the period ("long time.[8] For ..."), so a sentence opening
    with numbered markers followed by a new sentence ends the one before. Decided by majority over the
    paper: such openings against sentences that end in a numbered marker and a period ("... [8].").
    Papers that cite at the start of a sentence on purpose ("Lemma [21] Let F ...") end many sentences
    with a marker and keep their markers where they are.
    """
    sentences_opening_with_markers = 0
    sentences_ending_with_marker = 0
    for sentence in sentences:
        leading_markers = leading_numbered_markers(sentence)
        if (
            leading_markers
            and not text_after_markers(sentence, leading_markers)[:1].islower()
        ):
            sentences_opening_with_markers += 1
        children = list(sentence)
        if (
            children
            and is_numbered_marker(children[-1])
            and (children[-1].tail or "").strip().startswith((".", ").", "]."))
        ):
            sentences_ending_with_marker += 1
    return sentences_opening_with_markers > sentences_ending_with_marker


def caption_sentences_in(tei_root: ElementTree.Element) -> list[ElementTree.Element]:
    return [
        sentence
        for caption in tei_root.iter(f"{TEI}figDesc")
        for sentence in caption.iter(f"{TEI}s")
    ]


def find_figure_and_table_citation_markers(tei_xml: str) -> list[CitationMarker]:
    """
    The citation markers GROBID left as plain text in figure and table captions and in table cells,
    all unlinked. Each table row with a marker becomes one citing "sentence"; the caption and the
    header row go into its table_context.
    """
    tei_root = ElementTree.fromstring(tei_xml)
    citation_markers = []
    for caption_sentence in caption_sentences_in(tei_root):
        for citation_match in PLAIN_TEXT_CITATION_PATTERN.finditer(
            text_outside_citation_markers(caption_sentence)
        ):
            citation_markers.append(
                CitationMarker(
                    citation_match.group(),
                    element_text(caption_sentence),
                    [],
                    location="caption",
                )
            )
    for table_figure in tei_root.iter(f"{TEI}figure"):
        table = table_figure.find(f"{TEI}table")
        if table_figure.get("type") != "table" or table is None:
            continue
        row_texts = [
            " | ".join(element_text(cell) for cell in row.iter(f"{TEI}cell"))
            for row in table.iter(f"{TEI}row")
        ]
        heading = table_figure.find(f"{TEI}head")
        caption = table_figure.find(f"{TEI}figDesc")
        table_context = " ".join(
            part
            for part in (
                element_text(heading) if heading is not None else "",
                element_text(caption) if caption is not None else "",
                "| " + row_texts[0] if row_texts else "",
            )
            if part
        )
        for row_text in row_texts:
            for citation_match in PLAIN_TEXT_CITATION_PATTERN.finditer(row_text):
                citation_markers.append(
                    CitationMarker(
                        citation_match.group(),
                        row_text,
                        [],
                        location="table",
                        table_context=table_context,
                    )
                )
    return citation_markers


def find_label_citation_markers(tei_xml: str) -> list[CitationMarker]:
    """
    The label citations GROBID left as plain text in the body and captions ("[HH92, Hoc94]"), all
    unlinked: each comma-separated part in square brackets that is a whole label ("GR93" in
    "[GR93, Theorem 4.2]"). Most label markers GROBID tags; these are the ones it missed.
    """
    tei_root = ElementTree.fromstring(tei_xml)
    caption_sentences = set(caption_sentences_in(tei_root))
    text_by_sentence, _ = repair_sentence_splits(tei_root)
    citation_markers = []
    for sentence, sentence_text in text_by_sentence.items():
        for bracketed_match in BRACKETED_TEXT_PATTERN.finditer(
            text_outside_citation_markers(sentence)
        ):
            for part in re.split(r"[,;]", bracketed_match.group(1)):
                if LABEL_CITATION_PATTERN.fullmatch(part.strip()):
                    citation_markers.append(
                        CitationMarker(
                            part.strip(),
                            sentence_text,
                            [],
                            location=(
                                "caption" if sentence in caption_sentences else "text"
                            ),
                        )
                    )
    return citation_markers


def text_outside_citation_markers(sentence: ElementTree.Element) -> str:
    """The sentence's text without the markers GROBID already tagged, so they are not found twice."""
    text_parts = [sentence.text or ""]
    for child in sentence:
        if not (child.tag == f"{TEI}ref" and child.get("type") == "bibr"):
            text_parts.append("".join(child.itertext()))
        text_parts.append(child.tail or "")
    return " ".join("".join(text_parts).split())


def parse_bibl_struct(bibl_struct: ElementTree.Element) -> ExtractedReference:
    # <analytic> describes the cited article itself, <monogr> the journal/book/proceedings it appeared in.
    # A book or preprint has only <monogr>.
    cited_work = bibl_struct.find(f"{TEI}analytic")
    if cited_work is None:
        cited_work = bibl_struct.find(f"{TEI}monogr")

    title_element = cited_work.find(f"{TEI}title") if cited_work is not None else None
    # Only <author>, not <editor>, which also holds <persName> entries for proceedings and books.
    # Forename and surname are separate elements, so join their texts with a space ("C Cortes", not "CCortes").
    author_names = [
        " ".join(" ".join(person_name.itertext()).split())
        for person_name in (
            cited_work.iterfind(f"{TEI}author/{TEI}persName")
            if cited_work is not None
            else []
        )
    ]
    publication_date = bibl_struct.find(f".//{TEI}date[@type='published']")
    raw_reference_note = bibl_struct.find(f"{TEI}note[@type='raw_reference']")

    return ExtractedReference(
        reference_id=bibl_struct.get(XML_ID),
        raw_text=(
            element_text(raw_reference_note) if raw_reference_note is not None else ""
        ),
        title=element_text(title_element) if title_element is not None else None,
        authors=author_names,
        year=(
            (publication_date.get("when") or "")[:4] or None
            if publication_date is not None
            else None
        ),
        doi=identifier_of_type(bibl_struct, "DOI"),
        arxiv_id=(identifier_of_type(bibl_struct, "arXiv") or "").removeprefix("arXiv:")
        or None,
    )


def identifier_of_type(
    bibl_struct: ElementTree.Element, identifier_type: str
) -> str | None:
    identifier_element = bibl_struct.find(f".//{TEI}idno[@type='{identifier_type}']")
    return element_text(identifier_element) if identifier_element is not None else None


def element_text(element: ElementTree.Element) -> str:
    """All text inside an element, with whitespace collapsed."""
    return " ".join("".join(element.itertext()).split())
