"""Linking citation markers on exact matches: numbered, author-year (APA), labels, two lists."""

from src.extraction.citation_linking import (
    find_author_year_reference_ids,
    find_label_reference_ids,
    link_unlinked_citation_markers,
)
from src.extraction.grobid_extraction import (
    CitationMarker,
    ExtractedReference,
    PaperExtraction,
)


def reference(
    reference_id: str,
    raw_text: str,
    authors: list[str] | None = None,
    year: str | None = None,
):
    return ExtractedReference(
        reference_id, raw_text, None, authors or [], year, None, None
    )


class TestNumberedMarkers:
    def references(self) -> list[ExtractedReference]:
        return [
            reference(f"b{position}", f"Author {position}. Paper {position}. 2020.")
            for position in range(3)
        ]

    def test_numbers_in_parentheses_are_linked_from_grobids_own_links(self):
        paper_extraction = PaperExtraction(
            self.references(),
            [
                CitationMarker("(1)", "First sentence.", ["b0"]),
                CitationMarker("(2)", "Second sentence.", ["b1"]),
                CitationMarker("( 1 ,2 )", "Third sentence.", []),
            ],
        )
        link_unlinked_citation_markers(paper_extraction)
        assert paper_extraction.citation_markers[2].reference_ids == ["b0", "b1"]

    def test_second_reference_list_leaves_numbers_unlinked(self):
        # The supplement's list, numbered from 1 again, after a "References" heading.
        references = self.references() + [
            reference("b3", "References"),
            reference("b4", "Author 4. Paper 4. 2020."),
        ]
        paper_extraction = PaperExtraction(
            references,
            [
                CitationMarker("[1]", "Main text.", ["b0"]),
                CitationMarker("[1]", "Supplement text.", []),
            ],
        )
        link_unlinked_citation_markers(paper_extraction)
        assert paper_extraction.citation_markers[1].reference_ids == []


class TestAuthorYearMarkers:
    references = [
        reference(
            "b0", "Thomas, A., Parrott, B., & Smith, C. (2018). Platypus burrows."
        ),
        reference(
            "b1", "Thomas, A., Handasyde, K., & Jones, D. (2018). Platypus diving."
        ),
        reference("b2", "Hawke, T., Bino, G., & Kingsford, R. (2021). Platypus range."),
    ]

    def test_apa_names_in_between_decide(self):
        assert find_author_year_reference_ids(
            "(Thomas, Parrott, et al., 2018)", self.references
        ) == ["b0"]
        assert find_author_year_reference_ids(
            "(Thomas, Handasyde, et al. 2018)", self.references
        ) == ["b1"]

    def test_apa_last_author_after_ampersand(self):
        assert find_author_year_reference_ids(
            "(Hawke, Bino, & Kingsford, 2021)", self.references
        ) == ["b2"]

    def test_ambiguous_citation_stays_unlinked(self):
        assert (
            find_author_year_reference_ids("(Thomas et al., 2018)", self.references)
            == []
        )


class TestLabelMarkers:
    references = [
        reference(
            "b0",
            "M. Hochster and C. Huneke: Tight closure.",
            ["M Hochster", "C Huneke"],
            "1992",
        ),
        reference("b1", "S. Abhyankar: On the valuations.", ["S Abhyankar"], "1956"),
        reference(
            "b2",
            "A. Radford, R. Sutskever, B. Rao, C. Xu: Language models.",
            ["A Radford", "R Sutskever", "B Rao", "C Xu"],
            "2019",
        ),
    ]

    def test_initials_of_all_authors(self):
        assert find_label_reference_ids("[HH92]", self.references) == ["b0"]

    def test_single_authors_surname_start(self):
        assert find_label_reference_ids("[Abh56,", self.references) == ["b1"]

    def test_first_initials_and_more_authors(self):
        assert find_label_reference_ids("[RSR+19]", self.references) == ["b2"]

    def test_spaces_around_the_plus(self):
        # As GROBID writes GPT-3's labels.
        assert find_label_reference_ids("[RSR + 19,", self.references) == ["b2"]

    def test_ambiguous_label_stays_unlinked(self):
        second_hh92 = reference(
            "b3",
            "M. Hochster and C. Huneke: Phantom homology.",
            ["M Hochster", "C Huneke"],
            "1992",
        )
        assert find_label_reference_ids("[HH92]", self.references + [second_hh92]) == []
