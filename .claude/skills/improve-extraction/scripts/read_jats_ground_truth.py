"""
Read the expected references and citations of a PubMed Central article from its JATS XML (issue #21).

JATS is the publisher's structured full text. It is the answer key for papers without LaTeX source,
just as `\\bibitem` and `\\cite` are for arXiv papers:

- each <ref id="B3"> in the <ref-list> is an expected reference;
- each <xref ref-type="bibr" rid="B3"> is one citation of it, inside its sentence.

Publishers tag a range `[3–5]` as two xrefs, to 3 and 5, with a dash between them. The references in
between are cited too, so the range is expanded in the order of the reference list. Some (BMJ) tag
`11–18` or `11 12` as one xref to the first reference only; its numbers are expanded the same way.

Returns the same three things as the LaTeX readers: reference text by key, citation count by key,
and the citing sentences with the keys they cite.
"""

import re
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree

from check_citation_links import ExpectedCitingSentence, sentence_words

# Elements read as one block of text: a paragraph, a table cell, a section or caption title. Blocks
# don't nest in practice, and the walk stops at the first one, so no text is read twice.
TEXT_BLOCK_TAGS = {"p", "td", "th", "title"}
# The text between two xrefs of a range: "–" in "3–5", or "]–[" in "[3]–[5]".
RANGE_DASH_PATTERN = re.compile(r"[\s\])]*[–—-][\s\[(]*")
# A citation placed right after the period that ends its sentence (superscript styles): "disease.³".
CITATION_AFTER_PERIOD_PATTERN = re.compile(r"([.!?])(\x00[^\x00]*\x00)")
SENTENCE_BOUNDARY_PATTERN = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")
CITATION_PLACEHOLDER_PATTERN = re.compile(r"\x00([^\x00]*)\x00")
NUMBERS_ONLY_PATTERN = re.compile(r"[\[\]\d\s,–—-]+")
NUMBER_OR_RANGE_PATTERN = re.compile(r"(\d+)\s*[–—-]\s*(\d+)|(\d+)")


def element_text(element: ElementTree.Element) -> str:
    return " ".join(" ".join(element.itertext()).split())


def read_jats_ground_truth(
    jats_xml_path: Path,
) -> tuple[dict[str, str], Counter, list[ExpectedCitingSentence]]:
    article = ElementTree.parse(jats_xml_path).getroot()
    reference_list = article.find(".//back/ref-list")
    reference_text_by_key = {
        reference.get("id"): element_text(reference)
        for reference in (reference_list.iter("ref") if reference_list is not None else [])
    }
    reference_keys_in_order = list(reference_text_by_key)

    citation_count_by_key = Counter()
    citing_sentences = []
    for text_block in text_blocks_outside_reference_list(article):
        text_with_placeholders = text_with_citation_placeholders(text_block, reference_keys_in_order)
        text_with_placeholders = CITATION_AFTER_PERIOD_PATTERN.sub(r"\2\1", text_with_placeholders)
        for sentence in SENTENCE_BOUNDARY_PATTERN.split(text_with_placeholders):
            cited_keys = set()
            for placeholder_match in CITATION_PLACEHOLDER_PATTERN.finditer(sentence):
                keys_of_one_citation = set(placeholder_match.group(1).split())
                citation_count_by_key.update(keys_of_one_citation)
                cited_keys |= keys_of_one_citation
            if cited_keys:
                sentence_text = CITATION_PLACEHOLDER_PATTERN.sub(" ", sentence)
                citing_sentences.append(
                    ExpectedCitingSentence(sentence_words(sentence_text), cited_keys, " ".join(sentence_text.split()))
                )
    return reference_text_by_key, citation_count_by_key, citing_sentences


def text_blocks_outside_reference_list(element: ElementTree.Element) -> list[ElementTree.Element]:
    """
    Paragraphs, table cells and titles of the article. Left out: the front matter, the reference list
    and sub-articles (eLife's peer reviews, which the PDF doesn't contain).
    """
    if element.tag in ("front", "ref-list", "sub-article"):
        return []
    if element.tag in TEXT_BLOCK_TAGS:
        return [element]
    return [text_block for child in element for text_block in text_blocks_outside_reference_list(child)]


def text_with_citation_placeholders(text_block: ElementTree.Element, reference_keys_in_order: list[str]) -> str:
    """
    The block's text with each citation replaced by "\\x00B3 B4 B5\\x00", the keys it cites. Adjacent
    xrefs joined by a dash are one range citation.
    """
    pieces = []
    for piece in text_and_citation_pieces(text_block, reference_keys_in_order):
        if isinstance(piece, str) and pieces and isinstance(pieces[-1], str):
            pieces[-1] += piece  # "<sup>3</sup>–<sup>5</sup>" yields "", "–", "" between the two citations
        else:
            pieces.append(piece)
    merged_pieces = []
    for piece in pieces:
        is_range_end = (
            isinstance(piece, list)
            and len(merged_pieces) >= 2
            and isinstance(merged_pieces[-2], list)
            and RANGE_DASH_PATTERN.fullmatch(merged_pieces[-1])
        )
        if is_range_end:
            merged_pieces.pop()  # the dash
            range_start_keys = merged_pieces.pop()
            merged_pieces.append(range_start_keys + keys_between(range_start_keys[-1], piece[0], reference_keys_in_order) + piece)
        else:
            merged_pieces.append(piece)
    return "".join(
        "\x00" + " ".join(piece) + "\x00" if isinstance(piece, list) else piece for piece in merged_pieces
    )


def text_and_citation_pieces(element: ElementTree.Element, reference_keys_in_order: list[str]):
    """Yield the element's text in order: strings for text, a list of keys for each citation."""
    if element.tag == "xref" and element.get("ref-type") == "bibr":
        yield keys_of_citation(element, reference_keys_in_order)
        return
    yield element.text or ""
    for child in element:
        yield from text_and_citation_pieces(child, reference_keys_in_order)
        yield child.tail or ""


def keys_of_citation(xref: ElementTree.Element, reference_keys_in_order: list[str]) -> list[str]:
    """
    The xref's keys. One key with several numbers as text ("11–18", "11 12") stands for all of them:
    the first number is the key, the others are counted from it along the reference list.
    """
    keys = xref.get("rid", "").split()
    numbers = []
    for number_match in NUMBER_OR_RANGE_PATTERN.finditer(element_text(xref)):
        if number_match.group(3):
            numbers.append(int(number_match.group(3)))
        else:
            numbers.extend(range(int(number_match.group(1)), int(number_match.group(2)) + 1))
    if (
        len(keys) != 1
        or len(numbers) < 2
        or keys[0] not in reference_keys_in_order
        or not NUMBERS_ONLY_PATTERN.fullmatch(element_text(xref))
    ):
        return keys
    first_position = reference_keys_in_order.index(keys[0])
    positions = [first_position + number - numbers[0] for number in numbers]
    return [reference_keys_in_order[position] for position in positions if 0 <= position < len(reference_keys_in_order)]


def keys_between(first_key: str, last_key: str, reference_keys_in_order: list[str]) -> list[str]:
    if first_key not in reference_keys_in_order or last_key not in reference_keys_in_order:
        return []
    first_position = reference_keys_in_order.index(first_key)
    last_position = reference_keys_in_order.index(last_key)
    return reference_keys_in_order[first_position + 1 : last_position]
