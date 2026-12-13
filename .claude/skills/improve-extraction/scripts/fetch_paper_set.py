"""
Download the papers of a paper set into its git-ignored folder (issue #21):

- test:     paper_sets/test_set.csv into papers/test/ (the held-out test set);
- analysis: paper_sets/analysis_set.csv into papers/analysis/ (the set for analysing misses).

Only open-access papers:

- arXiv: the PDF and the LaTeX source, unpacked into source/ (the answer key, as for the dev set),
  at arXiv's documented rate of one request every 3 seconds;
- PubMed Central open-access subset: the PDF and the JATS XML as article.xml (the answer key), from
  the PMC open-data bucket on AWS, which serves both for every open-access article. Two papers per
  second, with a 30-second pause after every 10 papers.

Papers already downloaded are skipped. Run from the repo root:

    uv run --project temporal-worker python .claude/skills/improve-extraction/scripts/fetch_paper_set.py [test|analysis]
"""

import csv
import gzip
import io
import json
import re
import sys
import tarfile
import time
from pathlib import Path

import requests

# The data (paper sets, downloaded papers, analyses) lives in the repo, not in the skill.
EXTRACTION_FOLDER = Path(__file__).resolve().parents[4] / "experiments" / "extraction"
TEST_SET_MANIFEST = EXTRACTION_FOLDER / "paper_sets" / "test_set.csv"
TEST_PAPERS_FOLDER = EXTRACTION_FOLDER / "papers" / "test"
# The manifest and the download folder of each paper set.
MANIFEST_AND_FOLDER_BY_PAPER_SET = {
    "test": (TEST_SET_MANIFEST, TEST_PAPERS_FOLDER),
    "analysis": (EXTRACTION_FOLDER / "paper_sets" / "analysis_set.csv", EXTRACTION_FOLDER / "papers" / "analysis"),
}



def manifest_rows_by_paper_id() -> dict[str, dict]:
    """Every selected paper's manifest row (source, field, citation style), from all paper sets."""
    return {
        row["paper_id"]: row
        for manifest, _ in MANIFEST_AND_FOLDER_BY_PAPER_SET.values()
        if manifest.exists()
        for row in csv.DictReader(manifest.open())
    }


ARXIV_SECONDS_BETWEEN_REQUESTS = 3
PMC_SECONDS_BETWEEN_REQUESTS = 0
PMC_SECONDS_AFTER_EACH_PAPER = 0.5  # two papers per second
PMC_PAPERS_BEFORE_PAUSE = 10
PMC_PAUSE_SECONDS = 30
PMC_OPEN_DATA_URL = "https://pmc-oa-opendata.s3.amazonaws.com"
HTTP_HEADERS = {"User-Agent": "citation-extraction-research-script"}
REQUEST_TIMEOUT_SECONDS = 300


def download(url: str, seconds_to_wait_after: float) -> bytes:
    """Retry a dropped connection or a "slow down" answer (429, 503) twice, waiting longer each time."""
    for seconds_to_back_off in (30, 120):
        try:
            response = requests.get(url, headers=HTTP_HEADERS, timeout=REQUEST_TIMEOUT_SECONDS)
        except (requests.ConnectionError, requests.Timeout):
            time.sleep(seconds_to_back_off)
            continue
        if response.status_code in (429, 503):
            time.sleep(seconds_to_back_off)
            continue
        response.raise_for_status()
        time.sleep(seconds_to_wait_after)
        return response.content
    # Last attempt: let any error through.
    response = requests.get(url, headers=HTTP_HEADERS, timeout=REQUEST_TIMEOUT_SECONDS)
    response.raise_for_status()
    time.sleep(seconds_to_wait_after)
    return response.content


def download_arxiv_paper(arxiv_id: str, paper_folder: Path) -> None:
    """paper.pdf and the unpacked LaTeX source in source/. A source can be a tar archive or one gzipped .tex."""
    paper_folder.mkdir(parents=True, exist_ok=True)
    (paper_folder / "paper.pdf").write_bytes(download(f"https://arxiv.org/pdf/{arxiv_id}", ARXIV_SECONDS_BETWEEN_REQUESTS))
    source_archive = download(f"https://arxiv.org/e-print/{arxiv_id}", ARXIV_SECONDS_BETWEEN_REQUESTS)
    source_folder = paper_folder / "source"
    source_folder.mkdir(exist_ok=True)
    try:
        with tarfile.open(fileobj=io.BytesIO(source_archive)) as source_tar:
            # The "data" filter refuses absolute paths, links out of the folder and device files.
            source_tar.extractall(source_folder, filter="data")
    except tarfile.ReadError:
        # A single gzipped .tex; a PDF-only submission has no source, which leaves source/ empty.
        if source_archive.startswith(b"\x1f\x8b"):
            (source_folder / "main.tex").write_bytes(gzip.decompress(source_archive))


def latest_pmc_version_prefix(pmcid: str) -> str:
    """The bucket keeps one folder per article version ("PMC11299239.1/"); take the newest."""
    listing = download(f"{PMC_OPEN_DATA_URL}/?list-type=2&prefix={pmcid}.&delimiter=/", PMC_SECONDS_BETWEEN_REQUESTS)
    version_prefixes = re.findall(rf"<Prefix>({pmcid}\.(\d+)/)</Prefix>", listing.decode())
    if not version_prefixes:
        raise ValueError(f"{pmcid} is not in the PMC open-access bucket")
    return max(version_prefixes, key=lambda prefix_and_version: int(prefix_and_version[1]))[0]


def pmc_metadata(pmcid: str) -> dict:
    """The bucket's metadata: license_code, is_retracted, doi and the file names, among others."""
    version_prefix = latest_pmc_version_prefix(pmcid)
    version_name = version_prefix.rstrip("/")
    metadata = json.loads(download(f"{PMC_OPEN_DATA_URL}/{version_prefix}{version_name}.json", PMC_SECONDS_BETWEEN_REQUESTS))
    return metadata | {"version_prefix": version_prefix}


downloaded_pmc_paper_count = 0


def download_pmc_paper(version_prefix: str, paper_folder: Path) -> None:
    """paper.pdf and the JATS XML as article.xml; then wait, longer after every 10th paper."""
    global downloaded_pmc_paper_count
    version_name = version_prefix.rstrip("/")
    paper_folder.mkdir(parents=True, exist_ok=True)
    (paper_folder / "article.xml").write_bytes(
        download(f"{PMC_OPEN_DATA_URL}/{version_prefix}{version_name}.xml", PMC_SECONDS_BETWEEN_REQUESTS)
    )
    (paper_folder / "paper.pdf").write_bytes(
        download(f"{PMC_OPEN_DATA_URL}/{version_prefix}{version_name}.pdf", PMC_SECONDS_BETWEEN_REQUESTS)
    )
    downloaded_pmc_paper_count += 1
    time.sleep(PMC_SECONDS_AFTER_EACH_PAPER)
    if downloaded_pmc_paper_count % PMC_PAPERS_BEFORE_PAUSE == 0:
        time.sleep(PMC_PAUSE_SECONDS)


def download_listed_paper(paper_id: str, source: str, paper_folder: Path) -> None:
    if source == "arxiv":
        download_arxiv_paper(paper_id, paper_folder)
    else:
        download_pmc_paper(pmc_metadata(paper_id)["version_prefix"], paper_folder)


if __name__ == "__main__":
    manifest, papers_folder = MANIFEST_AND_FOLDER_BY_PAPER_SET[sys.argv[1] if len(sys.argv) > 1 else "test"]
    with manifest.open() as manifest_file:
        for test_paper in csv.DictReader(manifest_file):
            paper_folder = papers_folder / test_paper["paper_id"]
            if (paper_folder / "paper.pdf").exists():
                continue
            print(f"Downloading {test_paper['paper_id']} ({test_paper['field']})")
            download_listed_paper(test_paper["paper_id"], test_paper["source"], paper_folder)
