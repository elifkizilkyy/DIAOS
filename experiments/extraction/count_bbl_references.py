"""
Expected references for an arXiv paper, read from its LaTeX source (issue #21).

Reads every \\bibitem in the .bbl and .tex files of the unpacked source and returns its text,
keyed by citation key. Keyed, because some sources ship the same .bbl twice; .tex too, because
some papers write their bibliography inline instead of using BibTeX.
"""

import re
from pathlib import Path

# \bibitem{key} or \bibitem[label]{key}; the label can itself contain braces, e.g. [{Akbik et~al.(2018)}].
BIBITEM_PATTERN = re.compile(r"\\bibitem\s*(?:\[(?:[^\[\]]|\{[^{}]*\})*\])?\s*\{([^}]+)\}")
END_OF_BIBLIOGRAPHY = "\\end{thebibliography}"


def read_bibitem_texts(latex_source_folder: Path) -> dict[str, str]:
    bibitem_text_by_key = {}
    for latex_file in [*latex_source_folder.rglob("*.bbl"), *latex_source_folder.rglob("*.tex")]:
        latex_text = latex_file.read_text(errors="replace")
        bibitem_matches = list(BIBITEM_PATTERN.finditer(latex_text))
        for match_index, bibitem_match in enumerate(bibitem_matches):
            entry_end = (
                bibitem_matches[match_index + 1].start()
                if match_index + 1 < len(bibitem_matches)
                else latex_text.find(END_OF_BIBLIOGRAPHY, bibitem_match.end())
            )
            bibitem_text_by_key[bibitem_match.group(1).strip()] = latex_text[bibitem_match.end():entry_end]
    return bibitem_text_by_key


def count_bibitem_keys(latex_source_folder: Path) -> int:
    return len(read_bibitem_texts(latex_source_folder))


if __name__ == "__main__":
    import sys

    print(count_bibitem_keys(Path(sys.argv[1])))
