"""
Check every citation link against the LaTeX source (issue #21): is the sentence really citing the
reference it was linked to?

A link is a citing sentence from the PDF (or a table row) plus the reference it was attached to (by
GROBID or by our linker). The LaTeX source is split into sentences, and each sentence that contains a citation command
keeps the keys it cites. The PDF sentence is aligned to the LaTeX sentence(s) with the most similar
words (Dice coefficient on lower-case words; several when they tie, e.g. a sentence repeated with a
different citation), and the link is

- correct:           an aligned sentence cites the reference's key;
- wrong:             none does;
- merged_reference:  none does, but the sentence cites a reference GROBID never extracted on its own,
                     because it merged it into the linked entry. An extraction error, already counted
                     in recall, not a linking error;
- uncheckable:       no LaTeX sentence is similar enough (e.g. sentences mixed with table text), or the
                     reference matches no expected reference (junk), so its key is unknown.

Alignment is approximate (the PDF and LaTeX texts differ in markers, math and hyphenation), so a
"wrong" verdict can also be an alignment error; the wrong links are listed for a hand check.
"""

import re
from dataclasses import dataclass
from pathlib import Path

from count_latex_citations import CITE_COMMAND_PATTERN, read_compiled_paper_text

# Below this word similarity the PDF sentence is not considered found in the LaTeX source. Chosen by
# inspecting the alignments: sentences mixed with table text align at 0.57-0.62 to unrelated sentences.
MINIMUM_SENTENCE_SIMILARITY = 0.65

INLINE_MATH_PATTERN = re.compile(r"\$[^$]*\$")
COMMAND_WITH_LABEL_ARGUMENT_PATTERN = re.compile(r"\\(?:ref|eqref|label|url|href)\s*\{[^}]*\}")
LATEX_COMMAND_PATTERN = re.compile(r"\\[a-zA-Z]+\*?")
# A sentence ends at ". " (or ! ?) before a capital letter, a command or math, or at a blank line.
# A table row ends at "\\", so each row is checked on its own, like a table row from the PDF.
SENTENCE_BOUNDARY_PATTERN = re.compile(r"(?<=[.!?])\s+(?=[A-Z\\$])|\n\s*\n|\\\\")
# A period right before a citation is moved after it. Either the citation was placed after the period
# that ends its sentence ("upconversion.\cite{zhou} For ..."), as in the JATS reader, or the period
# ends an abbreviation ("Refs.~\cite{x}, we take ...") and the sentence must not be split there.
CITATION_AFTER_PERIOD_PATTERN = re.compile(r"([.!?])(~?\s*" + CITE_COMMAND_PATTERN.pattern + ")")


@dataclass
class ExpectedCitingSentence:
    words: set[str]
    cited_keys: set[str]
    text: str = ""  # the sentence as the answer key has it, for showing examples


@dataclass
class CheckedLink:
    sentence: str
    reference_id: str
    verdict: str  # "correct", "wrong", "merged_reference" or "uncheckable"
    aligned_latex_keys: list[str]
    similarity: float


def sentence_words(text: str) -> set[str]:
    """Lower-case words of 3+ letters, without citation commands, math, labels and LaTeX commands."""
    text = CITE_COMMAND_PATTERN.sub(" ", text)
    text = COMMAND_WITH_LABEL_ARGUMENT_PATTERN.sub(" ", text)
    text = INLINE_MATH_PATTERN.sub(" ", text)
    text = LATEX_COMMAND_PATTERN.sub(" ", text.replace("- ", ""))
    return set(re.findall(r"[a-z]{3,}", re.sub(r"[{}\-~]", "", text).lower()))


def read_latex_citing_sentences(latex_source_folder: Path) -> list[ExpectedCitingSentence]:
    compiled_text = CITATION_AFTER_PERIOD_PATTERN.sub(r"\2\1", read_compiled_paper_text(latex_source_folder))
    latex_citing_sentences = []
    for latex_sentence in SENTENCE_BOUNDARY_PATTERN.split(compiled_text):
        cited_keys = {
            citation_key.strip()
            for cite_command_match in CITE_COMMAND_PATTERN.finditer(latex_sentence)
            for citation_key in cite_command_match.group(1).split(",")
            if citation_key.strip()
        }
        if cited_keys:
            latex_citing_sentences.append(
                ExpectedCitingSentence(sentence_words(latex_sentence), cited_keys, " ".join(latex_sentence.split()))
            )
    return latex_citing_sentences


def word_similarity(first_words: set[str], second_words: set[str]) -> float:
    """Dice coefficient: shared words relative to the average size of both sentences."""
    if not first_words or not second_words:
        return 0.0
    return 2 * len(first_words & second_words) / (len(first_words) + len(second_words))


def check_links(
    links: list[tuple[str, str]],
    key_by_reference_id: dict[str, str],
    unextracted_keys: set[str],
    expected_citing_sentences: list[ExpectedCitingSentence],
) -> list[CheckedLink]:
    """
    Check (citing sentence, reference id) pairs, each pair once. `unextracted_keys` are the expected
    references no extracted reference matched (missed or merged).
    """
    checked_links = []
    for pdf_sentence, reference_id in dict.fromkeys(links):
        pdf_sentence_words = sentence_words(pdf_sentence)
        similarities = [word_similarity(pdf_sentence_words, expected_sentence.words) for expected_sentence in expected_citing_sentences]
        best_similarity = max(similarities, default=0.0)
        aligned_keys = {
            cited_key
            for similarity, expected_sentence in zip(similarities, expected_citing_sentences)
            if similarity == best_similarity
            for cited_key in expected_sentence.cited_keys
        }
        if reference_id not in key_by_reference_id or best_similarity < MINIMUM_SENTENCE_SIMILARITY:
            verdict = "uncheckable"
        elif key_by_reference_id[reference_id] in aligned_keys:
            verdict = "correct"
        elif aligned_keys & unextracted_keys:
            verdict = "merged_reference"
        else:
            verdict = "wrong"
        checked_links.append(
            CheckedLink(
                sentence=pdf_sentence,
                reference_id=reference_id,
                verdict=verdict,
                aligned_latex_keys=sorted(aligned_keys),
                similarity=round(best_similarity, 2),
            )
        )
    return checked_links
