"""
The shape the LLM's next-action decision must have in the research loop (issue #9).

Anything else (malformed JSON, a missing field, an unknown action) raises
pydantic.ValidationError, so Temporal retries the activity instead of the
workflow silently skipping an iteration.
"""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, TypeAdapter


class CompleteResearch(BaseModel):
    action: Literal["complete"]
    reason: str = ""


class UseTool(BaseModel):
    action: Literal["use_tool"]
    tool_name: str
    tool_args: dict[str, Any]
    reason: str = ""


next_action_parser = TypeAdapter(Annotated[CompleteResearch | UseTool, Field(discriminator="action")])


def parse_next_action(llm_response_text: str) -> dict[str, Any]:
    """Parse the LLM's JSON answer and check it is one of the two allowed next actions."""
    return next_action_parser.validate_json(llm_response_text).model_dump()
