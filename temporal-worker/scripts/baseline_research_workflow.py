"""
Baseline for the research-workflow bugs #8-#11 (PRs #37, #38, #41).

Runs the real ResearchWorkflow with its real activities on Temporal's local test server and
injects one fault per case:
- OpenAI is replaced by a scripted fake that answers, fails or returns malformed output.
- arXiv search can be made to fail (the arxiv package's Search raises).
- The tool-list activity can be made to fail.

Each case prints one row: how Temporal ended the run, what the client would show, and how often
each call was attempted. Run it unchanged on main (the "before") and on each PR branch (the
"after"), from temporal-worker/:

    uv run python scripts/baseline_research_workflow.py

No OpenAI key or network access is needed. The first run downloads Temporal's test server.
"""

import asyncio
import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from temporalio import activity
from temporalio.client import WorkflowFailureError
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from src.activities.dynamic_tool_activity import dynamic_tool_activity
from src.activities.llm_activities import llm_analyze, llm_plan_research
from src.activities.tool_registry_activities import get_available_tools, validate_tool_usage
from src.workflows.research_workflow import ResearchWorkflow

TASK_QUEUE = "baseline-research-queue"

# Test-server time (skipped, not waited for). The client sets no workflow timeout, so a run that
# reaches this limit would keep going forever in real use; it counts as "never ends". Temporal stops
# an activity's retries at the workflow timeout, which is why such runs end just before the limit.
WORKFLOW_TIME_LIMIT = timedelta(hours=2)

# Real time allowed per case, in case time skipping stalls.
WALL_CLOCK_LIMIT_SECONDS = 120

SEARCH_FOR_PAPERS = (
    '{"action": "use_tool", "tool_name": "arxiv_search_papers",'
    ' "tool_args": {"query": "attention mechanisms", "max_results": 1}, "reason": "first search"}'
)
COMPLETE_RESEARCH = '{"action": "complete", "reason": "enough papers found"}'
USE_TOOL_WITHOUT_TOOL_ARGS = '{"action": "use_tool", "tool_name": "arxiv_search_papers", "reason": "search"}'


@dataclass
class FaultCase:
    name: str
    related_issue: str
    scenario: str
    injected_fault: str
    planning_fails: bool = False
    next_action_fails: bool = False
    summary_fails: bool = False
    arxiv_search_fails: bool = False
    tool_list_fails: bool = False
    # The LLM's answer to the n-th next-action call; the last answer repeats.
    next_action_answers: list[str] = field(default_factory=lambda: [SEARCH_FOR_PAPERS, COMPLETE_RESEARCH])


FAULT_CASES = [
    FaultCase("clean", "-", "-", "none"),
    FaultCase("arxiv_down", "#8", "S2", "arXiv search raises ConnectionError on every call", arxiv_search_fails=True),
    FaultCase("planning_llm_down", "#8", "S4", "OpenAI times out on every planning call", planning_fails=True),
    FaultCase("next_action_llm_down", "#8, #10", "S4", "OpenAI times out on every next-action call", next_action_fails=True),
    FaultCase(
        "next_action_wrong_shape",
        "#9",
        "S4",
        "LLM always answers use_tool without tool_args",
        next_action_answers=[USE_TOOL_WITHOUT_TOOL_ARGS],
    ),
    FaultCase("summary_llm_down", "#8, #10", "S4", "OpenAI times out on every summary call", summary_fails=True),
    FaultCase("tool_list_down", "#11", "S2", "get_available_tools raises ConnectionError on every call", tool_list_fails=True),
]


class ScriptedOpenAIClient:
    """Stands in for openai.AsyncOpenAI: answers or fails as the fault case says, and counts calls."""

    def __init__(self, fault_case: FaultCase, call_counts: Counter):
        self.fault_case = fault_case
        self.call_counts = call_counts
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create_chat_completion))

    async def create_chat_completion(self, messages: list[dict], **other_request_arguments) -> SimpleNamespace:
        system_prompt = messages[0]["content"]
        if "research planning assistant" in system_prompt:
            self.call_counts["planning_llm"] += 1
            if self.fault_case.planning_fails:
                raise TimeoutError("OpenAI request timed out (injected)")
            answer_text = '{"key_concepts": ["attention"], "search_terms": ["attention mechanisms"]}'
        elif "research summarizer" in system_prompt:
            self.call_counts["summary_llm"] += 1
            if self.fault_case.summary_fails:
                raise TimeoutError("OpenAI request timed out (injected)")
            answer_text = "Summary of the research."
        else:
            self.call_counts["next_action_llm"] += 1
            if self.fault_case.next_action_fails:
                raise TimeoutError("OpenAI request timed out (injected)")
            answers = self.fault_case.next_action_answers
            answer_text = answers[min(self.call_counts["next_action_llm"], len(answers)) - 1]
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=answer_text))])


def scripted_arxiv_search_class(fault_case: FaultCase, call_counts: Counter) -> type:
    """A stand-in for arxiv.Search that returns one fixed paper, or fails if the case says so."""

    class ScriptedArxivSearch:
        def __init__(self, **search_arguments):
            pass

        def results(self):
            call_counts["arxiv_search"] += 1
            if fault_case.arxiv_search_fails:
                raise ConnectionError("arXiv API unreachable (injected)")
            publication_date = datetime(2017, 6, 12)
            yield SimpleNamespace(
                entry_id="http://arxiv.org/abs/1706.03762v7",
                title="Attention Is All You Need",
                authors=[SimpleNamespace(name="Ashish Vaswani")],
                summary="The Transformer architecture.",
                categories=["cs.CL"],
                primary_category="cs.CL",
                published=publication_date,
                updated=publication_date,
                pdf_url="http://arxiv.org/pdf/1706.03762v7",
            )

    return ScriptedArxivSearch


def failing_tool_list_activity(call_counts: Counter):
    """A stand-in for get_available_tools that always fails."""

    @activity.defn(name="get_available_tools")
    async def tool_list_that_always_fails() -> list:
        call_counts["tool_list"] += 1
        raise ConnectionError("tool registry unreachable (injected)")

    return tool_list_that_always_fails


def classify_outcome(fault_case: FaultCase, temporal_status: str, reported_success, run_duration: timedelta) -> str:
    """How a person watching the run would see this fault."""
    if temporal_status == "TIMED_OUT" or run_duration >= WORKFLOW_TIME_LIMIT - timedelta(minutes=5):
        return "never ends"
    if temporal_status == "FAILED":
        return "visible: FAILED"
    if reported_success is False:
        return "hidden: COMPLETED, success=False"
    if fault_case.name == "clean":
        return "ok"
    return "SILENT: COMPLETED, success=True"


async def run_fault_case(workflow_environment: WorkflowEnvironment, fault_case: FaultCase) -> dict:
    call_counts: Counter = Counter()
    tool_list_activity = failing_tool_list_activity(call_counts) if fault_case.tool_list_fails else get_available_tools

    with (
        patch("src.activities.llm_activities._get_openai_client", return_value=ScriptedOpenAIClient(fault_case, call_counts)),
        patch("src.tools.arxiv_client_mcp.ensure_mcp_server_available", AsyncMock(return_value=False)),
        patch("arxiv.Search", scripted_arxiv_search_class(fault_case, call_counts)),
    ):
        async with Worker(
            workflow_environment.client,
            task_queue=TASK_QUEUE,
            workflows=[ResearchWorkflow],
            activities=[dynamic_tool_activity, llm_analyze, llm_plan_research, tool_list_activity, validate_tool_usage],
        ):
            workflow_handle = await workflow_environment.client.start_workflow(
                ResearchWorkflow.run,
                args=["attention mechanisms", "baseline-user"],
                id=f"baseline-{fault_case.name}-{uuid.uuid4()}",
                task_queue=TASK_QUEUE,
                execution_timeout=WORKFLOW_TIME_LIMIT,
            )
            try:
                workflow_result = await asyncio.wait_for(workflow_handle.result(), WALL_CLOCK_LIMIT_SECONDS)
            except WorkflowFailureError:
                workflow_result = None
            workflow_description = await workflow_handle.describe()
            progress_at_end = await workflow_handle.query("get_current_status")

    temporal_status = workflow_description.status.name
    reported_success = workflow_result.get("success") if workflow_result else None
    run_duration = workflow_description.close_time - workflow_description.start_time
    return {
        "case": fault_case.name,
        "issue": fault_case.related_issue,
        "scenario": fault_case.scenario,
        "temporal_status": temporal_status,
        "success": reported_success,
        "outcome": classify_outcome(fault_case, temporal_status, reported_success, run_duration),
        "test_time_minutes": round(run_duration.total_seconds() / 60, 1),
        "papers_discovered": progress_at_end["papers_discovered"],
        "planning_llm": call_counts["planning_llm"],
        "next_action_llm": call_counts["next_action_llm"],
        "summary_llm": call_counts["summary_llm"],
        "arxiv_search": call_counts["arxiv_search"],
        "tool_list": call_counts["tool_list"],
    }


def print_markdown_table(result_rows: list[dict]) -> None:
    column_names = list(result_rows[0].keys())
    print("| " + " | ".join(column_names) + " |")
    print("|" + "---|" * len(column_names))
    for result_row in result_rows:
        print("| " + " | ".join(str(result_row[column_name]) for column_name in column_names) + " |")


async def main() -> None:
    print("Fault cases:")
    for fault_case in FAULT_CASES:
        print(f"- {fault_case.name}: {fault_case.injected_fault}")
    print()

    result_rows = []
    async with await WorkflowEnvironment.start_time_skipping() as workflow_environment:
        for fault_case in FAULT_CASES:
            result_rows.append(await run_fault_case(workflow_environment, fault_case))
    print_markdown_table(result_rows)


if __name__ == "__main__":
    asyncio.run(main())
