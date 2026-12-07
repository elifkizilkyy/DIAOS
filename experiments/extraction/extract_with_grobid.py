"""
Extract a paper's references and the sentences citing each one, using a local GROBID service (issue #21).

GROBID turns the PDF into TEI XML: the reference list as <biblStruct> entries, and the body text split
into sentences (<s>) where each citation marker is a <ref type="bibr" target="#b12"> pointing to its
reference. Citation consolidation (looking references up online) is switched off, so the result is
pure extraction from the PDF.
"""

import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass, field
from pathlib import Path

import requests

GROBID_FULLTEXT_URL = "http://localhost:8070/api/processFulltextDocument"
GROBID_TIMEOUT_SECONDS = 300

TEI = "{http://www.tei-c.org/ns/1.0}"
XML_ID = "{http://www.w3.org/XML/1998/namespace}id"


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
class PaperExtraction:
    references: list[ExtractedReference]
    # Citation markers GROBID found in the text but could not link to any reference.
    unlinked_citation_markers: list[str]


def request_grobid_tei(pdf_path: Path) -> str:
    """Send the PDF to GROBID and return its TEI XML. Raises on HTTP errors."""
    with pdf_path.open("rb") as pdf_file:
        grobid_response = requests.post(
            GROBID_FULLTEXT_URL,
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
    references_by_id = {
        bibl_struct.get(XML_ID): parse_bibl_struct(bibl_struct)
        for bibl_struct in tei_root.iter(f"{TEI}biblStruct")
        if bibl_struct.get(XML_ID)  # the paper's own header is a biblStruct without an id
    }

    unlinked_citation_markers = []
    for sentence in tei_root.find(f"{TEI}text").iter(f"{TEI}s"):
        sentence_text = element_text(sentence)
        for citation_marker in sentence.iter(f"{TEI}ref"):
            if citation_marker.get("type") != "bibr":
                continue
            cited_reference = references_by_id.get(citation_marker.get("target", "").removeprefix("#"))
            if cited_reference is None:
                unlinked_citation_markers.append(element_text(citation_marker))
            elif sentence_text not in cited_reference.citing_sentences:
                cited_reference.citing_sentences.append(sentence_text)

    return PaperExtraction(list(references_by_id.values()), unlinked_citation_markers)


def parse_bibl_struct(bibl_struct: ElementTree.Element) -> ExtractedReference:
    # <analytic> describes the cited article itself, <monogr> the journal/book/proceedings it appeared in.
    # A book or preprint has only <monogr>.
    cited_work = bibl_struct.find(f"{TEI}analytic")
    if cited_work is None:
        cited_work = bibl_struct.find(f"{TEI}monogr")

    title_element = cited_work.find(f"{TEI}title") if cited_work is not None else None
    # Only <author>, not <editor>, which also holds <persName> entries for proceedings and books.
    author_names = [
        element_text(person_name)
        for person_name in (cited_work.iterfind(f"{TEI}author/{TEI}persName") if cited_work is not None else [])
    ]
    publication_date = bibl_struct.find(f".//{TEI}date[@type='published']")
    raw_reference_note = bibl_struct.find(f"{TEI}note[@type='raw_reference']")

    return ExtractedReference(
        reference_id=bibl_struct.get(XML_ID),
        raw_text=element_text(raw_reference_note) if raw_reference_note is not None else "",
        title=element_text(title_element) if title_element is not None else None,
        authors=author_names,
        year=(publication_date.get("when") or "")[:4] or None if publication_date is not None else None,
        doi=identifier_of_type(bibl_struct, "DOI"),
        arxiv_id=(identifier_of_type(bibl_struct, "arXiv") or "").removeprefix("arXiv:") or None,
    )


def identifier_of_type(bibl_struct: ElementTree.Element, identifier_type: str) -> str | None:
    identifier_element = bibl_struct.find(f".//{TEI}idno[@type='{identifier_type}']")
    return element_text(identifier_element) if identifier_element is not None else None


def element_text(element: ElementTree.Element) -> str:
    """All text inside an element, with whitespace collapsed."""
    return " ".join("".join(element.itertext()).split())


def extract_references_with_grobid(pdf_path: Path) -> PaperExtraction:
    return parse_grobid_tei(request_grobid_tei(pdf_path))
