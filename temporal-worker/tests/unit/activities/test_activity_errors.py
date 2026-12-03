"""
Activities must raise errors instead of returning error dicts (issue #8),
so that Temporal sees the failure and applies the retry policy.
"""

import json
from unittest.mock import AsyncMock, Mock, patch

import pytest
from temporalio.exceptions import ApplicationError
from temporalio.testing import ActivityEnvironment

from src.activities.dynamic_tool_activity import dynamic_tool_activity
from src.activities.llm_activities import llm_analyze, llm_plan_research


def openai_client_returning(response_text: str) -> Mock:
    """An OpenAI client stub whose chat completion returns the given text."""
    completion = Mock()
    completion.choices = [Mock(message=Mock(content=response_text))]
    openai_client = Mock()
    openai_client.chat.completions.create = AsyncMock(return_value=completion)
    return openai_client


@pytest.mark.unit
@pytest.mark.asyncio
async def test_failing_tool_raises_instead_of_returning_error_result():
    async def tool_with_unreachable_api(tool_args):
        raise ConnectionError("arXiv API unreachable")

    with patch("src.activities.dynamic_tool_activity._get_tool_handler", AsyncMock(return_value=tool_with_unreachable_api)):
        with pytest.raises(ConnectionError):
            await ActivityEnvironment().run(dynamic_tool_activity, "arxiv_search_papers", {"query": "attention"})


@pytest.mark.unit
@pytest.mark.asyncio
async def test_unknown_tool_fails_without_retries():
    with pytest.raises(ApplicationError) as raised_error:
        await ActivityEnvironment().run(dynamic_tool_activity, "tool_that_does_not_exist", {})

    assert raised_error.value.non_retryable


@pytest.mark.unit
@pytest.mark.asyncio
async def test_malformed_llm_output_raises_instead_of_completing_the_research():
    truncated_json_response = '{"action": "use_tool", "tool_na'
    research_context = {"query": "attention mechanisms", "iteration": 0}

    with patch("src.activities.llm_activities._get_openai_client", return_value=openai_client_returning(truncated_json_response)):
        with pytest.raises(json.JSONDecodeError):
            await ActivityEnvironment().run(llm_analyze, research_context, ["arxiv_search_papers"])


@pytest.mark.unit
@pytest.mark.asyncio
async def test_llm_api_error_during_planning_raises_instead_of_returning_fallback_plan():
    openai_client = Mock()
    openai_client.chat.completions.create = AsyncMock(side_effect=TimeoutError("OpenAI request timed out"))

    with patch("src.activities.llm_activities._get_openai_client", return_value=openai_client):
        with pytest.raises(TimeoutError):
            await ActivityEnvironment().run(llm_plan_research, "attention mechanisms")
