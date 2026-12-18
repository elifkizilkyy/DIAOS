"""
Activities must raise errors instead of returning error dicts (issue #8),
and the LLM's next action must have the expected shape (issue #9),
so that Temporal sees the failure and applies the retry policy.
"""

from unittest.mock import AsyncMock, Mock, patch

import pytest
from pydantic import ValidationError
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
        with pytest.raises(ValidationError):
            await ActivityEnvironment().run(llm_analyze, research_context, ["arxiv_search_papers"])


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize("wrongly_shaped_response", [
    '{"action": "use_tool", "tool_name": "arxiv_search_papers"}',  # tool_args missing
    '{"action": "use_tool", "tool_args": {"query": "attention"}}',  # tool_name missing
    '{"action": "search_more", "reason": "not enough papers"}',  # unknown action
    '{"reason": "no action given"}',  # action missing
])
async def test_wrongly_shaped_llm_output_raises_instead_of_skipping_the_iteration(wrongly_shaped_response):
    research_context = {"query": "attention mechanisms", "iteration": 0}

    with patch("src.activities.llm_activities._get_openai_client", return_value=openai_client_returning(wrongly_shaped_response)):
        with pytest.raises(ValidationError):
            await ActivityEnvironment().run(llm_analyze, research_context, ["arxiv_search_papers"])


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize("valid_response, expected_next_action", [
    (
        '{"action": "complete", "reason": "enough papers found"}',
        {"action": "complete", "reason": "enough papers found"},
    ),
    (
        '{"action": "use_tool", "tool_name": "arxiv_search_papers", "tool_args": {"query": "attention"}}',
        {"action": "use_tool", "tool_name": "arxiv_search_papers", "tool_args": {"query": "attention"}, "reason": ""},
    ),
])
async def test_valid_llm_output_is_returned_as_next_action(valid_response, expected_next_action):
    research_context = {"query": "attention mechanisms", "iteration": 0}

    with patch("src.activities.llm_activities._get_openai_client", return_value=openai_client_returning(valid_response)):
        next_action = await ActivityEnvironment().run(llm_analyze, research_context, ["arxiv_search_papers"])

    assert next_action == expected_next_action


@pytest.mark.unit
@pytest.mark.asyncio
async def test_llm_api_error_during_planning_raises_instead_of_returning_fallback_plan():
    openai_client = Mock()
    openai_client.chat.completions.create = AsyncMock(side_effect=TimeoutError("OpenAI request timed out"))

    with patch("src.activities.llm_activities._get_openai_client", return_value=openai_client):
        with pytest.raises(TimeoutError):
            await ActivityEnvironment().run(llm_plan_research, "attention mechanisms")


def openai_client_cut_off(response_text: str) -> Mock:
    """An OpenAI client stub whose answer stopped at the token limit."""
    client = openai_client_returning(response_text)
    client.chat.completions.create.return_value.choices[0].finish_reason = "length"
    return client


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize("activity_call", [
    lambda: ActivityEnvironment().run(llm_plan_research, "attention mechanisms"),
    lambda: ActivityEnvironment().run(llm_analyze, {"query": "attention", "iteration": 0}, ["arxiv_search_papers"]),
    lambda: ActivityEnvironment().run(llm_analyze, {"query": "attention", "iteration": 1}, [], "summarize"),
], ids=["plan", "next_action", "summary"])
async def test_an_answer_cut_off_at_the_token_limit_fails_without_retries(activity_call):
    with patch("src.activities.llm_activities._get_openai_client", return_value=openai_client_cut_off('{"plan": "a long pl')):
        with pytest.raises(ApplicationError) as raised_error:
            await activity_call()

    assert raised_error.value.non_retryable
    assert raised_error.value.type == "LLMAnswerCutOff"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_a_complete_plan_is_returned():
    client = openai_client_returning('{"key_concepts": ["retrieval"]}')
    client.chat.completions.create.return_value.choices[0].finish_reason = "stop"

    with patch("src.activities.llm_activities._get_openai_client", return_value=client):
        result = await ActivityEnvironment().run(llm_plan_research, "retrieval-augmented generation")

    assert result["plan"] == {"key_concepts": ["retrieval"]}
