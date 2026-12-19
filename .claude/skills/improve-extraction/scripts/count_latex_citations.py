"""
Expected citations for an arXiv paper, read from its LaTeX source (issue #21).

Counts the citation commands per citation key in the text LaTeX actually compiles: the main file
plus every file it pulls in with \\input or \\include. Unused files are skipped, because some
sources ship old drafts or even a second copy of the whole paper.

One command with several keys (\\citep{a,b}) is one citation of each key. Only commands that print
a marker GROBID can link are counted: \\cite, \\citep, \\citet, \\citealp, ..., not \\citeauthor,
\\citeyear or \\nocite. Comments (% lines and comment environments) are removed first.
"""

import re
from collections import Counter
from pathlib import Path

# \cite{a}, \citep[see][p. 3]{a,b}, \Citet*{a}, \parencite{a}, ... \newcite and \shortcite are the ACL
# templates' versions of \citet and \citeyearpar.
CITE_COMMAND_PATTERN = re.compile(
    r"\\(?:[cC]ite[tp]?|citealp|citealt|citenum|newcite|shortcite|parencite|textcite|autocite)\*?\s*"
    r"(?:\[[^\]]*\]\s*){0,2}\{([^}]*)\}"
)
INPUT_COMMAND_PATTERN = re.compile(r"\\(?:input|include)\s*\{([^}]+)\}")
LINE_COMMENT_PATTERN = re.compile(r"(?<!\\)%.*")
HREF_TARGET_PATTERN = re.compile(r"\\href\s*\{[^}]*\}")
COMMENT_ENVIRONMENT_PATTERN = re.compile(r"\\begin\{comment\}.*?\\end\{comment\}", re.DOTALL)


def read_without_comments(latex_file: Path) -> str:
    # A link target may hold an unescaped % ("abs/2010A%26A...") that doesn't start a comment; it isn't
    # printed, so it is emptied first.
    latex_text = HREF_TARGET_PATTERN.sub(r"\\href{}", latex_file.read_text(errors="replace"))
    latex_text = LINE_COMMENT_PATTERN.sub("", latex_text)
    return COMMENT_ENVIRONMENT_PATTERN.sub("", latex_text)


def find_main_files(latex_source_folder: Path) -> list[Path]:
    """
    The files with \\begin{document} in the least nested folder that has any. arXiv compiles each of
    them and joins the PDFs (a paper and its supplement, main.tex and supp.tex); copies in subfolders,
    like an older version of the paper, are not compiled.
    """
    main_file_candidates = [
        latex_file for latex_file in latex_source_folder.rglob("*.tex") if "\\begin{document}" in read_without_comments(latex_file)
    ]
    least_nesting = min((len(latex_file.parts) for latex_file in main_file_candidates), default=0)
    return sorted(latex_file for latex_file in main_file_candidates if len(latex_file.parts) == least_nesting)


def read_compiled_paper_text(latex_source_folder: Path) -> str:
    """The text of every document the PDF contains, with included files in place and comments removed."""
    return "\n\n".join(
        read_compiled_text(main_file, main_file.parent) for main_file in find_main_files(latex_source_folder)
    )


def read_compiled_text(latex_file: Path, main_folder: Path) -> str:
    """The file's text with every \\input and \\include replaced by the included file's text."""

    def include_file(input_command_match: re.Match) -> str:
        included_file = main_folder / input_command_match.group(1).strip()
        if included_file.suffix != ".tex":
            included_file = included_file.with_name(included_file.name + ".tex")
        return read_compiled_text(included_file, main_folder) if included_file.exists() else ""

    return INPUT_COMMAND_PATTERN.sub(include_file, read_without_comments(latex_file))


def count_citations_by_key(latex_source_folder: Path) -> Counter[str]:
    compiled_text = read_compiled_paper_text(latex_source_folder)
    citation_count_by_key: Counter[str] = Counter()
    for cite_command_match in CITE_COMMAND_PATTERN.finditer(compiled_text):
        for citation_key in cite_command_match.group(1).split(","):
            if citation_key.strip():
                citation_count_by_key[citation_key.strip()] += 1
    return citation_count_by_key


if __name__ == "__main__":
    import sys

    print(count_citations_by_key(Path(sys.argv[1])).most_common())
