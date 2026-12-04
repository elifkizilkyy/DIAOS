"""
A failed run must show as FAILED in Temporal (issue #10), and an activity that keeps failing
must end the run after a bounded number of attempts instead of retrying forever (issue #11).
"""

import ast
import inspect
import uuid

import pytest
from temporalio import activity
from temporalio.client import WorkflowExecutionStatus, WorkflowFailureError
from temporalio.exceptions import ApplicationError
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from src.workflows import research_workflow
from src.workflows.research_workflow import ResearchWorkflow

TASK_QUEUE = "test-research-queue"


@pytest.mark.unit
def test_every_activity_call_sets_a_retry_policy():
    workflow_syntax_tree = ast.parse(inspect.getsource(research_workflow))
    activity_calls = [
        node for node in ast.walk(workflow_syntax_tree)
        if isinstance(node, ast.Call) and getattr(node.func, "attr", None) == "execute_activity"
    ]
    activity_calls_without_retry_policy = [
        call.lineno for call in activity_calls
        if "retry_policy" not in [keyword.arg for keyword in call.keywords]
    ]

    assert activity_calls
    assert activity_calls_without_retry_policy == []


@activity.defn(name="llm_plan_research")
async def planning_that_fails_permanently(research_query: str) -> dict:
    raise ApplicationError("OpenAI API key is invalid", non_retryable=True)


@activity.defn(name="llm_plan_research")
async def planning_that_succeeds(research_query: str) -> dict:
    return {"success": True, "plan": {}, "query": research_query}


@activity.defn(name="get_available_tools")
async def no_available_tools() -> list:
    return []


summary_attempt_count = 0


@activity.defn(name="llm_analyze")
async def analysis_that_completes_but_summary_always_fails(
    research_context: dict, available_tools: list, analysis_type: str = "next_action"
) -> dict:
    global summary_attempt_count
    if analysis_type == "summarize":
        summary_attempt_count += 1
        raise TimeoutError("OpenAI request timed out")
    return {"action": "complete", "reason": "nothing to research"}


async def run_research_workflow_with(workflow_environment: WorkflowEnvironment, mocked_activities: list):
    """Run ResearchWorkflow on a worker that uses the given mocked activities; return its handle."""
    async with Worker(
        workflow_environment.client,
        task_queue=TASK_QUEUE,
        workflows=[ResearchWorkflow],
        activities=mocked_activities,
    ):
        workflow_handle = await workflow_environment.client.start_workflow(
            ResearchWorkflow.run,
            args=["attention mechanisms", "test-user"],
            id=f"research-{uuid.uuid4()}",
            task_queue=TASK_QUEUE,
        )
        with pytest.raises(WorkflowFailureError):
            await workflow_handle.result()
        return workflow_handle


@pytest.mark.temporal
@pytest.mark.asyncio
async def test_unrecoverable_activity_error_marks_the_run_failed():
    async with await WorkflowEnvironment.start_time_skipping() as workflow_environment:
        workflow_handle = await run_research_workflow_with(workflow_environment, [planning_that_fails_permanently])

        workflow_description = await workflow_handle.describe()

    assert workflow_description.status == WorkflowExecutionStatus.FAILED


@pytest.mark.temporal
@pytest.mark.asyncio
async def test_permanently_failing_summary_stops_after_bounded_retries():
    global summary_attempt_count
    summary_attempt_count = 0

    async with await WorkflowEnvironment.start_time_skipping() as workflow_environment:
        workflow_handle = await run_research_workflow_with(
            workflow_environment,
            [planning_that_succeeds, no_available_tools, analysis_that_completes_but_summary_always_fails],
        )

        workflow_description = await workflow_handle.describe()

    assert workflow_description.status == WorkflowExecutionStatus.FAILED
    assert summary_attempt_count == research_workflow.BOUNDED_RETRY_POLICY.maximum_attempts
