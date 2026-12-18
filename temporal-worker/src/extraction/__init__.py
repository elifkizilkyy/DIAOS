"""
Reference and citation extraction (issue #21): a paper's references, and for each one the
sentences citing it, from the PDF through GROBID.

- `grobid_extraction`: calls GROBID and parses its TEI output, repairing its wrong sentence splits
  and references extracted twice; finds the markers GROBID left as plain text.
- `citation_linking`: corrects GROBID's links and links the markers it left unlinked, on exact
  matches only.

How this was measured and improved: experiments/extraction/results.md and the
`improve-extraction` skill.
"""

from pathlib import Path

from src.extraction.citation_linking import (
    correct_grobid_author_year_links,
    link_unlinked_citation_markers,
)
from src.extraction.grobid_extraction import (
    PaperExtraction,
    find_figure_and_table_citation_markers,
    find_label_citation_markers,
    parse_grobid_tei,
    request_grobid_tei,
)


def extract_references_and_citations(pdf_path: Path) -> PaperExtraction:
    """
    All four stages in order: GROBID's own links (as parsed by us), corrected author-year links,
    the markers GROBID left unlinked, and the markers it left as plain text. Raises when GROBID
    fails; nothing is caught.
    """
    tei_xml = request_grobid_tei(pdf_path)
    paper_extraction = parse_grobid_tei(tei_xml)
    correct_grobid_author_year_links(paper_extraction)
    link_unlinked_citation_markers(paper_extraction)
    paper_extraction.citation_markers.extend(
        find_figure_and_table_citation_markers(tei_xml)
        + find_label_citation_markers(tei_xml)
    )
    link_unlinked_citation_markers(paper_extraction)
    return paper_extraction
