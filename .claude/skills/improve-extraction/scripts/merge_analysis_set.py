"""
Merge the analysis set into the test set at the end of a round (issue #21): its rows are added to
paper_sets/test_set.csv with the next round number, its papers move from papers/analysis_set/ to
papers/test_set/, and paper_sets/analysis_set.csv is left with its header only, ready for the next
round. Run from the repo root once the round's fixes are measured and committed:

    uv run --project temporal-worker python .claude/skills/improve-extraction/scripts/merge_analysis_set.py
"""

import csv

from fetch_paper_set import MANIFEST_AND_FOLDER_BY_PAPER_SET

if __name__ == "__main__":
    test_set_manifest, test_papers_folder = MANIFEST_AND_FOLDER_BY_PAPER_SET["test_set"]
    analysis_set_manifest, analysis_papers_folder = MANIFEST_AND_FOLDER_BY_PAPER_SET["analysis_set"]
    with analysis_set_manifest.open() as manifest_file:
        analysis_set_reader = csv.DictReader(manifest_file)
        analysis_set_header = analysis_set_reader.fieldnames
        analysis_set_rows = list(analysis_set_reader)
    test_set_rows = list(csv.DictReader(test_set_manifest.open()))
    next_round = max(int(row["round"]) for row in test_set_rows) + 1

    with test_set_manifest.open("a", newline="") as manifest_file:
        test_set_writer = csv.DictWriter(manifest_file, fieldnames=[*analysis_set_header, "round"], lineterminator="\n")
        test_set_writer.writerows(row | {"round": next_round} for row in analysis_set_rows)
    for row in analysis_set_rows:
        paper_folder = analysis_papers_folder / row["paper_id"]
        if paper_folder.exists():
            paper_folder.rename(test_papers_folder / row["paper_id"])
    with analysis_set_manifest.open("w", newline="") as manifest_file:
        csv.writer(manifest_file, lineterminator="\n").writerow(analysis_set_header)
    print(f"Round {next_round}: {len(analysis_set_rows)} papers moved into the test set")
