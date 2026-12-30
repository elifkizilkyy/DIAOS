"""
Look one reference up through a running worker (ReferenceLookupWorkflow, #15) and print what each
source answered.

    uv run python scripts/lookup_reference.py --doi 10.1038/nature14539 --title "Deep learning"
    uv run python scripts/lookup_reference.py --title "Attention is all you need" --year 2017
    uv run python scripts/lookup_reference.py --raw "Vaswani A. et al. Attention is all you need. NeurIPS 2017"

Needs the stack up (docker-compose up -d) or a local worker on the same task queue.
"""

import argparse
import asyncio
import os
import uuid

from temporalio.client import Client

from src.lookup.models import LookupResult, ReferenceQuery
from src.workflows.reference_lookup import ReferenceLookupWorkflow


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--doi")
    parser.add_argument("--arxiv-id")
    parser.add_argument("--pmid")
    parser.add_argument("--title")
    parser.add_argument("--authors", nargs="*", default=[], help="surnames")
    parser.add_argument("--year", type=int)
    parser.add_argument("--raw", default="", help="the reference as printed")
    parser.add_argument("--sources", nargs="*", help="default: crossref openalex arxiv")
    return parser.parse_args()


def show(result: LookupResult) -> None:
    for outcome in result.outcomes:
        line = f"{outcome.source:9} {outcome.status:9} {outcome.query}"
        if outcome.status == "failed":
            line += f"  [{outcome.error_type}] {outcome.error}"
        elif outcome.status == "skipped":
            line += f"  {outcome.error}"
        print(line)
        for record in outcome.records:
            ids = " ".join(part for part in (record.doi and f"doi:{record.doi}", record.arxiv_id and f"arXiv:{record.arxiv_id}") if part)
            print(f"            {record.year}  {record.title[:70]}  {', '.join(record.authors[:3])}  {ids}")


async def main() -> None:
    args = parse_args()
    query = ReferenceQuery(
        reference_id="cli",
        raw_text=args.raw or args.title or "",
        doi=args.doi,
        arxiv_id=args.arxiv_id,
        pmid=args.pmid,
        title=args.title,
        author_surnames=args.authors,
        year=args.year,
    )
    client = await Client.connect(os.getenv("TEMPORAL_HOST", "localhost:7233"), namespace=os.getenv("TEMPORAL_NAMESPACE", "default"))
    workflow_id = f"lookup-{uuid.uuid4().hex[:8]}"
    print(f"Workflow {workflow_id} (see it in the Temporal UI, http://localhost:8080)\n")
    result = await client.execute_workflow(
        ReferenceLookupWorkflow.run,
        args=[query, args.sources],
        id=workflow_id,
        task_queue=os.getenv("TEMPORAL_TASK_QUEUE", "research-agent-queue"),
        result_type=LookupResult,
    )
    show(result)


if __name__ == "__main__":
    asyncio.run(main())
