"""
Select a paper set: open-access papers across fields, each with a machine-readable answer key
(issue #21). Run once per set; it downloads each paper while checking it and writes the set's
manifest. To get the same papers again later, use fetch_paper_set.py, which reads the manifest.

- test:     30 papers from 2023, the held-out test set (paper_sets/test_set.csv, papers/test/);
- analysis: 100 papers from 2024 across broader fields, for analysing misses (paper_sets/analysis_set.csv,
            papers/analysis/).

One query per stratum (field), in the set's year; the first candidate that passes the checks is taken:

- arXiv (LaTeX source as answer key): 20-150 `\\bibitem`s and at least one `\\cite`. For the strata
  marked `prefer_label_style`, a paper whose references use labels like `[VSP+17]` is taken first,
  because that is the style GROBID misses; if none is among the candidates, the first valid paper.
- PubMed Central open-access subset (JATS XML as answer key): CC BY or CC0, not retracted, 20-150
  references and at least 20 tagged citations.

Papers of the dev set (papers/dev/) and of the other sets are never taken again. Run from the repo root:

    uv run --project temporal-worker python .claude/skills/improve-extraction/scripts/select_paper_set.py [test|analysis]
"""

import csv
import re
import shutil
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import requests
from count_bbl_references import read_bibitem_texts
from count_latex_citations import count_citations_by_key, find_main_files
from fetch_paper_set import (
    ARXIV_SECONDS_BETWEEN_REQUESTS,
    EXTRACTION_FOLDER,
    HTTP_HEADERS,
    MANIFEST_AND_FOLDER_BY_PAPER_SET,
    REQUEST_TIMEOUT_SECONDS,
    download,
    download_arxiv_paper,
    download_pmc_paper,
    pmc_metadata,
)
from read_jats_ground_truth import read_jats_ground_truth

MINIMUM_REFERENCES = 20
MAXIMUM_REFERENCES = 150
MINIMUM_TAGGED_CITATIONS = 20
CANDIDATES_PER_STRATUM = 25
ACCEPTED_PMC_LICENSES = {"CC BY", "CC0"}
EUROPE_PMC_SEARCH_URL = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"

# A label made of author initials and a two-digit year, from alpha-style bibliographies: "VSP+17", "Kat05".
LABEL_STYLE_PATTERN = re.compile(r"^[A-Z][A-Za-z+]{0,7}\d{2}[a-z]?$")
BIBITEM_LABEL_PATTERN = re.compile(r"\\bibitem\s*\[\{?([^\]]*?)\}?\]")


@dataclass
class Stratum:
    field: str
    source: str  # "arxiv" or "pmc"
    query: str  # an arXiv category or a journal name as Europe PMC knows it
    prefer_label_style: bool = False


TEST_SET_STRATA = [
    Stratum("mathematics: combinatorics", "arxiv", "math.CO", prefer_label_style=True),
    Stratum("mathematics: probability", "arxiv", "math.PR", prefer_label_style=True),
    Stratum("mathematics: number theory", "arxiv", "math.NT", prefer_label_style=True),
    Stratum("computer science: algorithms", "arxiv", "cs.DS", prefer_label_style=True),
    Stratum("physics: high-energy theory", "arxiv", "hep-th"),
    Stratum("physics: condensed matter", "arxiv", "cond-mat.str-el"),
    Stratum("physics: optics", "arxiv", "physics.optics"),
    Stratum("astrophysics: galaxies", "arxiv", "astro-ph.GA"),
    Stratum("astrophysics: stars", "arxiv", "astro-ph.SR"),
    Stratum("statistics: methodology", "arxiv", "stat.ME"),
    Stratum("statistics: applications", "arxiv", "stat.AP"),
    Stratum("electrical engineering: signal processing", "arxiv", "eess.SP"),
    Stratum("electrical engineering: control", "arxiv", "eess.SY"),
    Stratum("economics: econometrics", "arxiv", "econ.EM"),
    Stratum("biology: populations and evolution", "arxiv", "q-bio.PE"),
    Stratum("medicine: general", "pmc", "PLoS Med"),
    Stratum("medicine: general", "pmc", "BMC Med"),
    Stratum("medicine: clinical", "pmc", "BMJ Open"),
    Stratum("medicine: clinical", "pmc", "Front Med (Lausanne)"),
    Stratum("biology: life sciences", "pmc", "Elife"),
    Stratum("biology: life sciences", "pmc", "PLoS Biol"),
    Stratum("biology: multidisciplinary", "pmc", "Nat Commun"),
    Stratum("engineering: sensors", "pmc", "Sensors (Basel)"),
    Stratum("engineering: multidisciplinary", "pmc", "R Soc Open Sci"),
    Stratum("chemistry", "pmc", "ACS Omega"),
    Stratum("chemistry", "pmc", "Molecules"),
    Stratum("environmental science", "pmc", "Environ Int"),
    Stratum("environmental science", "pmc", "Environ Health"),
    Stratum("psychology", "pmc", "Front Psychol"),
    Stratum("neuroscience", "pmc", "Front Hum Neurosci"),
]

# Broader than the test set: other arXiv categories and other journals, no preference for a style.
ANALYSIS_SET_STRATA = [
    Stratum("mathematics: algebraic geometry", "arxiv", "math.AG"),
    Stratum("mathematics: analysis of PDEs", "arxiv", "math.AP"),
    Stratum("mathematics: optimization and control", "arxiv", "math.OC"),
    Stratum("mathematics: differential geometry", "arxiv", "math.DG"),
    Stratum("mathematics: geometric topology", "arxiv", "math.GT"),
    Stratum("mathematics: representation theory", "arxiv", "math.RT"),
    Stratum("mathematics: numerical analysis", "arxiv", "math.NA"),
    Stratum("physics: quantum physics", "arxiv", "quant-ph"),
    Stratum("physics: general relativity", "arxiv", "gr-qc"),
    Stratum("physics: nuclear theory", "arxiv", "nucl-th"),
    Stratum("physics: nuclear experiment", "arxiv", "nucl-ex"),
    Stratum("physics: high-energy phenomenology", "arxiv", "hep-ph"),
    Stratum("physics: high-energy experiment", "arxiv", "hep-ex"),
    Stratum("physics: lattice", "arxiv", "hep-lat"),
    Stratum("physics: materials science", "arxiv", "cond-mat.mtrl-sci"),
    Stratum("physics: soft condensed matter", "arxiv", "cond-mat.soft"),
    Stratum("physics: statistical mechanics", "arxiv", "cond-mat.stat-mech"),
    Stratum("physics: mesoscale and nanoscale", "arxiv", "cond-mat.mes-hall"),
    Stratum("physics: fluid dynamics", "arxiv", "physics.flu-dyn"),
    Stratum("physics: chemical physics", "arxiv", "physics.chem-ph"),
    Stratum("physics: biological physics", "arxiv", "physics.bio-ph"),
    Stratum("physics: plasma physics", "arxiv", "physics.plasm-ph"),
    Stratum("physics: atmospheric and oceanic", "arxiv", "physics.ao-ph"),
    Stratum("physics: physics and society", "arxiv", "physics.soc-ph"),
    Stratum("physics: chaotic dynamics", "arxiv", "nlin.CD"),
    Stratum("astrophysics: cosmology", "arxiv", "astro-ph.CO"),
    Stratum("astrophysics: high-energy", "arxiv", "astro-ph.HE"),
    Stratum("astrophysics: planets", "arxiv", "astro-ph.EP"),
    Stratum("astrophysics: instrumentation", "arxiv", "astro-ph.IM"),
    Stratum("computer science: language", "arxiv", "cs.CL"),
    Stratum("computer science: vision", "arxiv", "cs.CV"),
    Stratum("computer science: security", "arxiv", "cs.CR"),
    Stratum("computer science: software engineering", "arxiv", "cs.SE"),
    Stratum("computer science: human-computer interaction", "arxiv", "cs.HC"),
    Stratum("computer science: robotics", "arxiv", "cs.RO"),
    Stratum("computer science: databases", "arxiv", "cs.DB"),
    Stratum("computer science: machine learning", "arxiv", "cs.LG"),
    Stratum("computer science: networking", "arxiv", "cs.NI"),
    Stratum("computer science: distributed computing", "arxiv", "cs.DC"),
    Stratum("computer science: programming languages", "arxiv", "cs.PL"),
    Stratum("computer science: logic", "arxiv", "cs.LO"),
    Stratum("electrical engineering: image and video", "arxiv", "eess.IV"),
    Stratum("electrical engineering: audio and speech", "arxiv", "eess.AS"),
    Stratum("finance: statistical finance", "arxiv", "q-fin.ST"),
    Stratum("finance: risk management", "arxiv", "q-fin.RM"),
    Stratum("biology: neurons and cognition", "arxiv", "q-bio.NC"),
    Stratum("biology: quantitative methods", "arxiv", "q-bio.QM"),
    Stratum("statistics: machine learning", "arxiv", "stat.ML"),
    Stratum("statistics: computation", "arxiv", "stat.CO"),
    Stratum("economics: general", "arxiv", "econ.GN"),
    Stratum("multidisciplinary", "pmc", "PLoS One"),
    Stratum("multidisciplinary", "pmc", "Sci Rep"),
    Stratum("multidisciplinary", "pmc", "Sci Adv"),
    Stratum("multidisciplinary", "pmc", "PNAS Nexus"),
    Stratum("multidisciplinary", "pmc", "PeerJ"),
    Stratum("multidisciplinary", "pmc", "Heliyon"),
    Stratum("multidisciplinary", "pmc", "Wellcome Open Res"),
    Stratum("medicine: clinical", "pmc", "JAMA Netw Open"),
    Stratum("medicine: clinical", "pmc", "J Clin Med"),
    Stratum("medicine: clinical trials", "pmc", "Trials"),
    Stratum("medicine: diagnostics", "pmc", "Diagnostics (Basel)"),
    Stratum("medicine: cardiology", "pmc", "Front Cardiovasc Med"),
    Stratum("medicine: endocrinology", "pmc", "Front Endocrinol (Lausanne)"),
    Stratum("medicine: oncology", "pmc", "Cancers (Basel)"),
    Stratum("medicine: oncology", "pmc", "Front Oncol"),
    Stratum("medicine: psychiatry", "pmc", "BMC Psychiatry"),
    Stratum("medicine: infectious diseases", "pmc", "BMC Infect Dis"),
    Stratum("medicine: tropical diseases", "pmc", "PLoS Negl Trop Dis"),
    Stratum("medicine: malaria", "pmc", "Malar J"),
    Stratum("medicine: translational", "pmc", "EBioMedicine"),
    Stratum("medicine: digital health", "pmc", "J Med Internet Res"),
    Stratum("public health", "pmc", "BMC Public Health"),
    Stratum("public health", "pmc", "Int J Environ Res Public Health"),
    Stratum("immunology", "pmc", "Front Immunol"),
    Stratum("virology", "pmc", "Viruses"),
    Stratum("microbiology", "pmc", "Front Microbiol"),
    Stratum("microbiology", "pmc", "Microbiome"),
    Stratum("microbiology", "pmc", "Antibiotics (Basel)"),
    Stratum("microbiology", "pmc", "PLoS Pathog"),
    Stratum("nutrition", "pmc", "Nutrients"),
    Stratum("food science", "pmc", "Foods"),
    Stratum("neuroscience", "pmc", "Front Neurosci"),
    Stratum("biology: cell biology", "pmc", "Cell Rep"),
    Stratum("biology: molecular biology", "pmc", "Int J Mol Sci"),
    Stratum("biology: genetics", "pmc", "PLoS Genet"),
    Stratum("biology: genomics", "pmc", "Genome Biol"),
    Stratum("biology: nucleic acids", "pmc", "Nucleic Acids Res"),
    Stratum("biology: computational", "pmc", "PLoS Comput Biol"),
    Stratum("biology: bioinformatics", "pmc", "BMC Bioinformatics"),
    Stratum("biology: multidisciplinary", "pmc", "Commun Biol"),
    Stratum("biology: evolution", "pmc", "Proc Biol Sci"),
    Stratum("ecology", "pmc", "Ecol Evol"),
    Stratum("plant science", "pmc", "Front Plant Sci"),
    Stratum("plant science", "pmc", "Plants (Basel)"),
    Stratum("animal science", "pmc", "Animals (Basel)"),
    Stratum("engineering: materials", "pmc", "Materials (Basel)"),
    Stratum("engineering: polymers", "pmc", "Polymers (Basel)"),
    Stratum("engineering: nanomaterials", "pmc", "Nanomaterials (Basel)"),
    Stratum("engineering: microsystems", "pmc", "Micromachines (Basel)"),
    Stratum("engineering: bioengineering", "pmc", "Bioengineering (Basel)"),
]


@dataclass
class PaperSet:
    publication_year: int
    manifest: Path
    papers_folder: Path
    strata: list[Stratum]


PAPER_SETS = {
    "test": PaperSet(2023, *MANIFEST_AND_FOLDER_BY_PAPER_SET["test"], TEST_SET_STRATA),  # after every dev paper
    "analysis": PaperSet(2024, *MANIFEST_AND_FOLDER_BY_PAPER_SET["analysis"], ANALYSIS_SET_STRATA),
}


def arxiv_candidates(category: str, publication_year: int) -> list[str]:
    """Papers whose primary category is this one, in submission order within the year."""
    feed = download(
        "https://export.arxiv.org/api/query?search_query="
        f"cat:{category}+AND+submittedDate:[{publication_year}01010000+TO+{publication_year}12312359]"
        f"&sortBy=submittedDate&sortOrder=ascending&max_results={CANDIDATES_PER_STRATUM}",
        ARXIV_SECONDS_BETWEEN_REQUESTS,
    ).decode()
    arxiv_ids = []
    for entry in feed.split("<entry>")[1:]:
        arxiv_id = re.search(r"<id>http://arxiv\.org/abs/([^<]+?)(?:v\d+)?</id>", entry).group(1)
        if f'<arxiv:primary_category term="{category}"' in entry or f'primary_category term="{category}"' in entry:
            arxiv_ids.append(arxiv_id)
    return arxiv_ids


def europe_pmc_candidates(journal: str, publication_year: int) -> list[str]:
    """Research articles of the journal in the PMC open-access subset. Europe PMC sometimes answers empty or times out: retry."""
    query = (
        f'JOURNAL:"{journal}" AND OPEN_ACCESS:y AND IN_PMC:y AND PUB_YEAR:{publication_year} '
        'AND PUB_TYPE:"research-article" AND LICENSE:"cc by"'
    )
    for _ in range(3):
        try:
            response = requests.get(
                EUROPE_PMC_SEARCH_URL,
                params={"query": query, "format": "json", "pageSize": CANDIDATES_PER_STRATUM, "resultType": "lite"},
                headers=HTTP_HEADERS,
                timeout=REQUEST_TIMEOUT_SECONDS,
            )
        except (requests.ConnectionError, requests.Timeout):
            time.sleep(30)
            continue
        time.sleep(1)
        if response.ok and response.text.strip():
            return [result["pmcid"] for result in response.json()["resultList"]["result"] if result.get("pmcid")]
    raise RuntimeError(f"Europe PMC gave no answer for {journal}")


def latex_citation_style(source_folder: Path) -> str:
    """'label' for alpha-style labels, 'author-year' for natbib labels with a year, else 'numbered'."""
    bibitem_labels = [
        label
        for bbl_or_tex_file in [*source_folder.rglob("*.bbl"), *source_folder.rglob("*.tex")]
        for label in BIBITEM_LABEL_PATTERN.findall(bbl_or_tex_file.read_text(errors="ignore"))
    ]
    if not bibitem_labels:
        return "numbered"
    if sum(1 for label in bibitem_labels if LABEL_STYLE_PATTERN.match(label)) > len(bibitem_labels) / 2:
        return "label"
    if sum(1 for label in bibitem_labels if re.search(r"(19|20)\d\d", label)) > len(bibitem_labels) / 2:
        return "author-year"
    return "numbered"


def jats_citation_style(jats_xml_path: Path) -> str:
    """'numbered' when most tagged citations read like numbers, else 'author-year'."""
    citation_texts = re.findall(r'<xref[^>]*ref-type="bibr"[^>]*>(.*?)</xref>', jats_xml_path.read_text())
    numbered_count = sum(1 for citation_text in citation_texts if re.fullmatch(r"[\s\d,–\-\[\]]+", citation_text))
    return "numbered" if numbered_count > len(citation_texts) / 2 else "author-year"


def check_arxiv_paper(paper_folder: Path) -> dict | None:
    """The manifest row, or None when the source has no usable answer key."""
    source_folder = paper_folder / "source"
    if not find_main_files(source_folder):
        return None  # no file with \begin{document}, e.g. a PDF-only submission
    expected_reference_count = len(read_bibitem_texts(source_folder))
    expected_citation_count = sum(count_citations_by_key(source_folder).values())
    if not MINIMUM_REFERENCES <= expected_reference_count <= MAXIMUM_REFERENCES or not expected_citation_count:
        return None
    return {
        "citation_style": latex_citation_style(source_folder),
        "license": "arXiv",
        "expected_references": expected_reference_count,
        "expected_citations": expected_citation_count,
    }


def check_pmc_paper(pmcid: str, paper_folder: Path) -> dict | None:
    metadata = pmc_metadata(pmcid)
    if metadata["license_code"] not in ACCEPTED_PMC_LICENSES or metadata["is_retracted"] or not metadata.get("pdf_url"):
        return None
    download_pmc_paper(metadata["version_prefix"], paper_folder)
    reference_text_by_key, citation_count_by_key, _ = read_jats_ground_truth(paper_folder / "article.xml")
    expected_citation_count = sum(citation_count_by_key.values())
    if (
        not MINIMUM_REFERENCES <= len(reference_text_by_key) <= MAXIMUM_REFERENCES
        or expected_citation_count < MINIMUM_TAGGED_CITATIONS
    ):
        return None
    return {
        "citation_style": jats_citation_style(paper_folder / "article.xml"),
        "license": metadata["license_code"],
        "expected_references": len(reference_text_by_key),
        "expected_citations": expected_citation_count,
    }


def select_paper(stratum: Stratum, paper_set: PaperSet, already_selected_ids: set[str]) -> dict:
    """Download candidates until one passes; delete the folders of those that don't."""
    if stratum.source == "arxiv":
        candidate_ids = arxiv_candidates(stratum.query, paper_set.publication_year)
    else:
        candidate_ids = europe_pmc_candidates(stratum.query, paper_set.publication_year)
    first_valid_row = None
    for candidate_id in candidate_ids:
        if candidate_id in already_selected_ids:
            continue
        paper_folder = paper_set.papers_folder / candidate_id
        if stratum.source == "arxiv":
            download_arxiv_paper(candidate_id, paper_folder)
            checked_row = check_arxiv_paper(paper_folder)
        else:
            checked_row = check_pmc_paper(candidate_id, paper_folder)
        if checked_row is None:
            shutil.rmtree(paper_folder, ignore_errors=True)
            continue
        row = {
            "paper_id": candidate_id,
            "source": stratum.source,
            "field": stratum.field,
            "query": stratum.query,
            **checked_row,
        }
        if not stratum.prefer_label_style or row["citation_style"] == "label":
            if first_valid_row:
                shutil.rmtree(paper_set.papers_folder / first_valid_row["paper_id"], ignore_errors=True)
            return row
        if first_valid_row is None:
            first_valid_row = row
        else:
            shutil.rmtree(paper_folder, ignore_errors=True)
    if first_valid_row is None:
        raise RuntimeError(f"No candidate passed for {stratum.field} ({stratum.query})")
    return first_valid_row


def write_manifest(manifest_rows: list[dict], manifest: Path) -> None:
    with manifest.open("w", newline="") as manifest_file:
        manifest_writer = csv.DictWriter(manifest_file, fieldnames=list(manifest_rows[0]))
        manifest_writer.writeheader()
        manifest_writer.writerows(manifest_rows)


def ids_in_other_sets(paper_set: PaperSet) -> set[str]:
    """The dev papers and the papers of every other set's manifest, so no paper is in two sets."""
    taken_ids = {folder.name for folder in (EXTRACTION_FOLDER / "papers" / "dev").iterdir()}
    for other_set in PAPER_SETS.values():
        if other_set is not paper_set and other_set.manifest.exists():
            taken_ids |= {row["paper_id"] for row in csv.DictReader(other_set.manifest.open())}
    return taken_ids


if __name__ == "__main__":
    # Resumable: the manifest is written after every stratum, and strata already in it are skipped.
    paper_set = PAPER_SETS[sys.argv[1] if len(sys.argv) > 1 else "test"]
    paper_set.papers_folder.mkdir(exist_ok=True)
    manifest_rows = list(csv.DictReader(paper_set.manifest.open())) if paper_set.manifest.exists() else []
    for stratum in paper_set.strata:
        if stratum.query in {row["query"] for row in manifest_rows}:
            continue
        already_selected_ids = {row["paper_id"] for row in manifest_rows} | ids_in_other_sets(paper_set)
        try:
            selected_row = select_paper(stratum, paper_set, already_selected_ids)
        except RuntimeError as no_paper_error:
            print(f"SKIPPED: {no_paper_error}", flush=True)  # e.g. a journal name Europe PMC doesn't know
            continue
        print(selected_row, flush=True)
        manifest_rows.append(selected_row)
        write_manifest(manifest_rows, paper_set.manifest)
