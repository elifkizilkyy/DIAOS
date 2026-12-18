"""
Correct GROBID's citation links and link the markers it found but could not link (issue #21).

GROBID marks `(Cho et al., 2014a)` as a citation but often leaves it without a target, e.g. because
its parsed year drops the letter (`2014a` and `2014b` both become 2014). We parse each unlinked
marker and link it only on an exact match. A wrong link is worse than a missing one: the claim would
be judged against the wrong paper. So a citation that matches no reference, or more than one, stays
unlinked.

Author-year markers (`Cho et al., 2014a`, `Roy and Roth, 2015`, `Radford et al., b`, APA's
`Thomas, Parrott, et al., 2018`) must match, in the reference's raw text:
- the first author's surname;
- for "X and Y" (or "X & Y"), the second surname as the author right after "and" or "&";
- for APA's "X, Y, et al." or "X, Y, & Z", the surnames in between anywhere among the authors;
- the year and letter as printed in the raw text (`2014a`), or the letter alone at its end (`, b.`).
Accents and case are ignored (`Hénaff` = `henaff`). When several references still match, the number of
authors decides ("X and Y" two, "X et al." three or more, "X, Y, and Z" three), else the citation
stays unlinked.

The same author-year match also re-checks the markers GROBID did link, and corrects them where it
finds a different reference: GROBID matches a surname against any name in a reference, so it links
`Yang et al., 2019` to "Yang You, ...".

Numbered markers (`[5] [38] [31]`, `8]`, `( 15 ,16 )`) are split into numbers. A number is mapped to the reference
GROBID itself linked it to elsewhere in the paper. A number never linked takes the offset between
number and list position of its nearest linked neighbours, when both agree. Counting positions in
the list alone would be wrong after a junk or merged entry.
"""

import re
import unicodedata
from dataclasses import dataclass

from src.extraction.grobid_extraction import (
    LABEL_CITATION_PATTERN,
    NUMBERED_MARKER_PATTERN,
    ExtractedReference,
    PaperExtraction,
)

# One citation inside a marker: "Cho et al., 2014a", "Roy and Roth, 2015", "Liu et al., 2019b,a",
# "Radford et al., b", and APA's "Thomas, Parrott, et al., 2018", "Hawke, Bino, & Kingsford, 2021".
# Text around it ("inter alia", "GPT-3 (") is skipped by searching, not matching.
AUTHOR_YEAR_CITATION_PATTERN = re.compile(
    r"(?P<first_surname>[A-Z][^\s,;()&]*)"
    r"(?P<middle_surnames>(?:,\s+[A-Z][^\s,;()&\d]*(?=,\s*(?:and\b|&|et\s+al)))*)"
    r"(?:,?\s+(?:and|&)\s+(?P<second_surname>[A-Z][^\s,;()&]*))?"
    r"(?P<et_al>,?\s+et\s+al\.?)?"
    r"[\s,(]*"
    r"(?P<year>(?:19|20)\d\d)?"
    r"(?P<letters>[a-z](?:,[a-z])*)?(?!\w)"
)
# A reference list heading GROBID read as a reference: "References", "Supplementary References".
REFERENCE_LIST_HEADING_PATTERN = re.compile(
    r"\W*(?:supplementary |supporting |additional )?(?:references?|bibliography|literature cited)\W*",
    re.IGNORECASE,
)
NUMBER_OR_RANGE_PATTERN = re.compile(r"(\d+)\s*[–-]\s*(\d+)|(\d+)")


@dataclass
class AddedLink:
    marker: str
    sentence: str
    reference_id: str


def normalized(text: str) -> str:
    """Lower case without accents: 'Hénaff' -> 'henaff', 'Marasović' -> 'marasovic'."""
    decomposed_text = unicodedata.normalize("NFKD", text)
    return "".join(
        character
        for character in decomposed_text
        if not unicodedata.combining(character)
    ).lower()


def has_first_author(reference: ExtractedReference, surname: str) -> bool:
    """
    The raw text's first author ends or starts with the surname: "Cho, K., ...", "K. He, X. Zhang, ...",
    "Zeyuan Allen-Zhu and Yuanzhi Li. ...". Read from the raw text first, because GROBID's parsed authors
    can be wrong (it splits "Allen-Zhu" into "Zeyuan Allen" and "-Zhu").
    """
    surname = normalized(surname)
    first_author_in_raw_text = re.split(
        r",| and ", normalized(reference.raw_text), maxsplit=1
    )[0].strip()
    # Fallback for a single author, where no comma ends the name: "Chin-Yew Lin. ROUGE: ...".
    first_author_parsed = normalized(reference.authors[0]) if reference.authors else ""
    return any(
        is_name_with_surname(first_author, surname)
        for first_author in (first_author_in_raw_text, first_author_parsed)
    )


def is_name_with_surname(name: str, surname: str) -> bool:
    """
    'cho' (from "Cho, K."), 'zeyuan allen-zhu' or 'cho k.' have the surname; 'yang you' does not have
    the surname 'yang', it is a first name. The name may run on into the title when no comma ends it
    ("chin-yew lin. rouge: ..."), so only the part before ". " followed by a word counts.
    """
    # Cut off the title at a period after a whole word ("lin. rouge"), not after an initial ("k. he").
    name = re.split(r"(?<=[a-z]{2})\.\s+", name, maxsplit=1)[0].strip()
    if name == surname or name.endswith(" " + surname):
        return True
    # Surname followed by initials only: "cho k." or "cho k. h." (each a single letter and a dot or space).
    initials = name[len(surname) :].strip()
    return (
        name.startswith(surname + " ")
        and re.fullmatch(r"([a-z](\.\s*|\s+|$))+", initials) is not None
    )


def has_last_author(reference: ExtractedReference, surname: str) -> bool:
    """
    "X and Y" cites a reference with exactly the two authors X and Y, so Y must come right after "and":
    "Zeyuan Allen-Zhu and Yuanzhi Li", "Schuster, M. and Paliwal, K. K.", but not "Allen-Zhu, Yuanzhi Li,
    and Zhao Song".
    """
    return (
        re.search(
            rf"(?:\band|&)\s+(?:\S+\s+){{0,3}}{re.escape(normalized(surname))}\b",
            normalized(reference.raw_text),
        )
        is not None
    )


def has_middle_authors(
    reference: ExtractedReference, middle_surnames: list[str]
) -> bool:
    """APA's "Thomas, Parrott, et al.": the surnames named between the first and the last are authors too."""
    raw_text = normalized(reference.raw_text)
    return all(
        re.search(rf"\b{re.escape(normalized(surname))}\b", raw_text)
        for surname in middle_surnames
    )


def has_author_count_of_marker(
    reference: ExtractedReference, named_author_count: int, et_al: str | None
) -> bool:
    """
    Tie-breaker when several references match: "X and Y" has two authors, "X et al." three or more,
    "X, Y, and Z" three. "Roy and Roth, 2015" vs "Roy, Vieira, and Roth, 2015". Uses GROBID's author
    count, which can be wrong, so it only narrows candidates down and never links on its own.
    """
    if et_al:
        return len(reference.authors) >= max(3, named_author_count + 1)
    return len(reference.authors) == named_author_count


def has_year_and_letter(
    reference: ExtractedReference, year: str | None, letter: str | None
) -> bool:
    raw_text = normalized(reference.raw_text)
    if year and letter:
        return re.search(rf"{year}{letter}(?![a-z])", raw_text) is not None
    if year:
        return year in raw_text
    # No year printed, only the letter: "Radford et al., b" cites a reference ending in ", b."
    return re.search(rf",\s*{letter}\.?\s*$", raw_text) is not None


def find_author_year_reference_ids(
    marker_text: str, references: list[ExtractedReference]
) -> list[str]:
    reference_ids = []
    for citation_match in AUTHOR_YEAR_CITATION_PATTERN.finditer(marker_text):
        year = citation_match.group("year")
        letters = (
            citation_match.group("letters").split(",")
            if citation_match.group("letters")
            else [None]
        )
        if not year and letters == [None]:
            continue  # a capitalised word, not a citation
        middle_surnames = re.findall(
            r"[^\s,]+", citation_match.group("middle_surnames")
        )
        named_author_count = (
            1
            + len(middle_surnames)
            + (1 if citation_match.group("second_surname") else 0)
        )
        for letter in letters:
            candidates = [
                reference
                for reference in references
                if has_first_author(reference, citation_match.group("first_surname"))
                and has_middle_authors(reference, middle_surnames)
                and (
                    not citation_match.group("second_surname")
                    or has_last_author(
                        reference, citation_match.group("second_surname")
                    )
                )
                and has_year_and_letter(reference, year, letter)
            ]
            if len(candidates) > 1:
                candidates = [
                    reference
                    for reference in candidates
                    if has_author_count_of_marker(
                        reference, named_author_count, citation_match.group("et_al")
                    )
                ]
            if len(candidates) == 1:
                reference_ids.append(candidates[0].reference_id)
    return reference_ids


def has_label(
    reference: ExtractedReference, letters: str, more_authors: bool, two_digit_year: str
) -> bool:
    """
    The label alpha styles build from the authors and the year: a single author's surname start
    ("Abh56", Abhyankar 1956), or the initials of all surnames ("HH92"), or of the first few followed
    by "+" when there are more ("RSR+19"). Uses GROBID's parsed authors and year: the label isn't in
    the reference's text.
    """
    if not reference.authors or not (reference.year or "").endswith(two_digit_year):
        return False
    surnames = [normalized(author.split()[-1]) for author in reference.authors]
    letters = normalized(letters)
    initials = "".join(surname[0] for surname in surnames)
    if more_authors:
        return len(surnames) > len(letters) and initials.startswith(letters)
    return initials == letters or (
        len(surnames) == 1 and surnames[0].startswith(letters)
    )


def find_label_reference_ids(
    marker_text: str, references: list[ExtractedReference]
) -> list[str]:
    """Each label in the marker linked to the single reference that has it; ambiguous labels stay unlinked."""
    reference_ids = []
    for label_match in LABEL_CITATION_PATTERN.finditer(marker_text):
        candidates = [
            reference
            for reference in references
            if has_label(
                reference,
                label_match.group("letters"),
                bool(label_match.group("more_authors")),
                label_match.group("year"),
            )
        ]
        if len(candidates) == 1:
            reference_ids.append(candidates[0].reference_id)
    return reference_ids


def numbers_in_marker(marker_text: str) -> list[int]:
    numbers = []
    for number_match in NUMBER_OR_RANGE_PATTERN.finditer(marker_text):
        if number_match.group(3):
            numbers.append(int(number_match.group(3)))
        else:
            numbers.extend(
                range(int(number_match.group(1)), int(number_match.group(2)) + 1)
            )
    return numbers


def learn_reference_id_by_number(paper_extraction: PaperExtraction) -> dict[int, str]:
    """Numbers GROBID linked itself, from markers holding a single number ('[41]', '[41,')."""
    reference_ids_by_number: dict[int, set[str]] = {}
    for citation_marker in paper_extraction.citation_markers:
        if len(citation_marker.reference_ids) == 1 and NUMBERED_MARKER_PATTERN.match(
            citation_marker.text
        ):
            marker_numbers = numbers_in_marker(citation_marker.text)
            if len(marker_numbers) == 1:
                reference_ids_by_number.setdefault(marker_numbers[0], set()).add(
                    citation_marker.reference_ids[0]
                )
    # A number linked to two different references is not trusted.
    return {
        number: ids.pop()
        for number, ids in reference_ids_by_number.items()
        if len(ids) == 1
    }


def find_numbered_reference_ids(
    marker_text: str,
    reference_id_by_number: dict[int, str],
    references: list[ExtractedReference],
) -> list[str]:
    if not any(
        bracket in marker_text for bracket in "[]()"
    ) or not NUMBERED_MARKER_PATTERN.match(marker_text):
        return []  # e.g. "16 32 64" from a table header
    position_by_reference_id = {
        reference.reference_id: position
        for position, reference in enumerate(references)
    }
    offset_by_number = {
        number: position_by_reference_id[reference_id] - number
        for number, reference_id in reference_id_by_number.items()
    }
    reference_ids = []
    for number in numbers_in_marker(marker_text):
        if number in reference_id_by_number:
            reference_ids.append(reference_id_by_number[number])
            continue
        known_numbers_below = [
            known_number for known_number in offset_by_number if known_number < number
        ]
        known_numbers_above = [
            known_number for known_number in offset_by_number if known_number > number
        ]
        neighbour_offsets = set()
        if known_numbers_below:
            neighbour_offsets.add(offset_by_number[max(known_numbers_below)])
        if known_numbers_above:
            neighbour_offsets.add(offset_by_number[min(known_numbers_above)])
        if len(neighbour_offsets) == 1:
            position = number + neighbour_offsets.pop()
            if 0 <= position < len(references):
                reference_ids.append(references[position].reference_id)
    return reference_ids


@dataclass
class CorrectedLink:
    marker: str
    sentence: str
    grobid_reference_id: str
    corrected_reference_ids: list[str]


def rebuild_citing_sentences(paper_extraction: PaperExtraction) -> None:
    """Recompute every reference's citing sentences from the markers' current links."""
    references_by_id = {
        reference.reference_id: reference for reference in paper_extraction.references
    }
    for reference in paper_extraction.references:
        reference.citing_sentences = []
    for citation_marker in paper_extraction.citation_markers:
        for reference_id in citation_marker.reference_ids:
            if (
                citation_marker.sentence
                not in references_by_id[reference_id].citing_sentences
            ):
                references_by_id[reference_id].citing_sentences.append(
                    citation_marker.sentence
                )


def correct_grobid_author_year_links(
    paper_extraction: PaperExtraction,
) -> list[CorrectedLink]:
    """
    Re-check GROBID's own author-year links with the same exact match. GROBID matches the cited surname
    against any name in a reference (`Yang et al., 2019` -> "Yang You, ..."). Where our match finds a
    single, different reference, ours replaces GROBID's; where ours finds none (unparsable or
    ambiguous), GROBID's link stays. Numbered links are left alone: the numbered linking learns from them.
    """
    corrected_links = []
    for citation_marker in paper_extraction.citation_markers:
        if not citation_marker.reference_ids or NUMBERED_MARKER_PATTERN.match(
            citation_marker.text
        ):
            continue
        our_reference_ids = list(
            dict.fromkeys(
                find_author_year_reference_ids(
                    citation_marker.text, paper_extraction.references
                )
            )
        )
        if our_reference_ids and not set(citation_marker.reference_ids) <= set(
            our_reference_ids
        ):
            corrected_links.append(
                CorrectedLink(
                    citation_marker.text,
                    citation_marker.sentence,
                    citation_marker.reference_ids[0],
                    our_reference_ids,
                )
            )
            citation_marker.reference_ids = our_reference_ids
    rebuild_citing_sentences(paper_extraction)
    return corrected_links


def has_second_reference_list(references: list[ExtractedReference]) -> bool:
    """
    A list heading after the first reference starts a second list, e.g. the supplement's, numbered
    from 1 again. A number then can mean a reference in either list.
    """
    return any(
        REFERENCE_LIST_HEADING_PATTERN.fullmatch(reference.raw_text)
        for reference in references[1:]
    )


def link_unlinked_citation_markers(
    paper_extraction: PaperExtraction,
) -> list[AddedLink]:
    """
    Link what can be linked exactly, add the citing sentences, and return the links added. With two
    reference lists, numbered markers stay unlinked: which list a number refers to isn't known.
    """
    references_by_id = {
        reference.reference_id: reference for reference in paper_extraction.references
    }
    reference_id_by_number = (
        {}
        if has_second_reference_list(paper_extraction.references)
        else learn_reference_id_by_number(paper_extraction)
    )
    added_links = []
    for citation_marker in paper_extraction.unlinked_citation_markers():
        reference_ids = (
            find_numbered_reference_ids(
                citation_marker.text,
                reference_id_by_number,
                paper_extraction.references,
            )
            or find_author_year_reference_ids(
                citation_marker.text, paper_extraction.references
            )
            or find_label_reference_ids(
                citation_marker.text, paper_extraction.references
            )
        )
        for reference_id in dict.fromkeys(reference_ids):
            citation_marker.reference_ids.append(reference_id)
            cited_reference = references_by_id[reference_id]
            if citation_marker.sentence not in cited_reference.citing_sentences:
                cited_reference.citing_sentences.append(citation_marker.sentence)
            added_links.append(
                AddedLink(citation_marker.text, citation_marker.sentence, reference_id)
            )
    return added_links
