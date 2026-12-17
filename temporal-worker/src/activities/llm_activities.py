"""
LLM activities for research planning, analysis, and decision-making.
Uses OpenAI for intelligent research orchestration.
"""

import json
import os
from typing import Any, Dict, List

from temporalio import activity
from temporalio.exceptions import ApplicationError


# The LLM is reached through the OpenAI API, which OpenAI and most gateways and providers offer
# (RWTH KI:connect, Ollama, vLLM, ...). LLM_BASE_URL selects the endpoint (default: OpenAI), and
# LLM_MODEL is the model name that endpoint lists.
LLM_MODEL = os.getenv("LLM_MODEL", "gpt-4.1-mini")

# Answer length limits. Models differ a lot in how long they answer (gpt-oss-120b writes much
# longer plans than gpt-4.1-mini, and its reasoning counts against the limit), so these leave room;
# a cut-off answer still fails loudly below. The summary needs the most: by then the context holds
# full paper text (4000 was cut off in a live run, F-007).
PLAN_MAX_TOKENS = 4000
NEXT_ACTION_MAX_TOKENS = 2000
SUMMARY_MAX_TOKENS = 12000


def _answer_text(response: Any, purpose: str, max_tokens: int) -> str:
    """
    The text of the LLM's answer. Raises a non-retryable error if the answer was cut off at
    max_tokens: the JSON would be incomplete, and a retry with the same prompt is cut off again.
    """
    choice = response.choices[0]
    if choice.finish_reason == "length":
        raise ApplicationError(
            f"The LLM's {purpose} answer was cut off at the token limit ({max_tokens} tokens, model {LLM_MODEL})",
            type="LLMAnswerCutOff",
            non_retryable=True,
        )
    return choice.message.content


def _get_openai_client():
    """Lazy initialization of OpenAI client to avoid sandbox restrictions."""
    import openai
    return openai.AsyncOpenAI(api_key=os.getenv("LLM_API_KEY"), base_url=os.getenv("LLM_BASE_URL") or None)


@activity.defn
async def llm_plan_research(research_query: str) -> Dict[str, Any]:
    """
    Plan research strategy using LLM based on user query.
    
    Args:
        research_query: User's research question or topic
        
    Returns:
        Research plan with strategy and initial steps
    """
    
    activity.logger.info(f"Planning research for: {research_query}")
    
    system_prompt = """You are a research planning assistant. Given a research query, create a comprehensive research plan.

Your plan should include:
1. Key concepts to explore
2. Potential search terms for academic papers
3. Expected types of papers to find (theoretical, empirical, review, etc.)
4. Citation analysis strategy
5. Validation approach for ideas

Respond with a JSON object containing the research plan."""

    user_prompt = f"""Research Query: {research_query}

Create a detailed research plan for this query. Focus on academic paper discovery and analysis."""

    openai_client = _get_openai_client()
    response = await openai_client.chat.completions.create(
        model=LLM_MODEL,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt}
        ],
        temperature=0.1,
        max_tokens=PLAN_MAX_TOKENS,
        response_format={"type": "json_object"}
    )
    
    plan = json.loads(_answer_text(response, "research plan", PLAN_MAX_TOKENS))
    
    activity.logger.info("Research plan generated successfully")
    return {
        "success": True,
        "plan": plan,
        "query": research_query
    }


@activity.defn
async def llm_analyze(
    research_context: Dict[str, Any], 
    available_tools: List[str], 
    analysis_type: str = "next_action"
) -> Dict[str, Any]:
    """
    Analyze research context and decide next action or generate summary.
    
    Args:
        research_context: Current research state and findings
        available_tools: List of available research tools
        analysis_type: Type of analysis ("next_action" or "summarize")
        
    Returns:
        Analysis results with recommended actions or summary
    """
    
    activity.logger.info(f"Performing {analysis_type} analysis")
    
    if analysis_type == "summarize":
        return await _generate_research_summary(research_context)
    
    system_prompt = f"""You are a research agent analyzer. Based on the current research context and available tools, decide the next best action.

Available tools: {', '.join(available_tools)}

Your response must be a JSON object with either:
1. {{"action": "complete", "reason": "why research is complete"}}
2. {{"action": "use_tool", "tool_name": "tool_name", "tool_args": {{"arg": "value"}}, "reason": "why this tool"}}

IMPORTANT - Tool Usage Guidelines:
- For arxiv_search_papers: Always provide "query" parameter
- For extract_sections: Always provide "paper_text" parameter. "sections" is optional
- For extract_citations: Provide either "paper_text" OR "paper_url"
- For process_pdf: Always provide "pdf_url" parameter. "sections" is optional
- For citation analysis: Always provide "paper_ids" parameter
- For similarity tools: Always provide required text parameters

Consider:
- What information is missing
- Which tools would provide the most value
- Whether enough research has been conducted
- Quality and relevance of current findings
- Ensure you provide all required arguments for chosen tools"""

    user_prompt = f"""Current Research Context:
{json.dumps(research_context, indent=2, default=str)}

Based on this context, what should be the next action?

CRITICAL SEARCH GUIDELINES:
1. For the FIRST search, use the EXACT query terms: "{research_context.get('query', '').replace('deep research on ', '').replace('research on ', '')}"
2. Do NOT add assumed context (like "advertising", "machine learning", etc.) unless explicitly in the original query
3. Keep search queries simple and direct - the original term alone often works best
4. Only expand search terms AFTER initial results show the topic area

For the current research query "{research_context.get('query', '')}", your FIRST search should be:
- arxiv_search_papers: {{"query": "{research_context.get('query', '').replace('deep research on ', '').replace('research on ', '')}", "max_results": 10}}

Other tool examples:
- extract_sections: {{"paper_text": "full paper content here"}}
- extract_citations: {{"paper_text": "paper content with citations"}}
- process_pdf: {{"pdf_url": "https://arxiv.org/pdf/1234.5678.pdf"}}

IMPORTANT: Use exact search terms first. Do not assume what the topic is about. Ensure all required arguments are provided."""

    openai_client = _get_openai_client()
    response = await openai_client.chat.completions.create(
        model=LLM_MODEL,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt}
        ],
        temperature=0.1,
        max_tokens=NEXT_ACTION_MAX_TOKENS,
        response_format={"type": "json_object"}
    )
    
    # Imported here, like the OpenAI client, to keep pydantic out of the workflow sandbox.
    from src.activities.next_action_schema import parse_next_action

    next_action = parse_next_action(_answer_text(response, "next action", NEXT_ACTION_MAX_TOKENS))

    activity.logger.info(f"Analysis completed: {next_action['action']}")
    return next_action


async def _generate_research_summary(research_context: Dict[str, Any]) -> Dict[str, Any]:
    """Generate comprehensive research summary."""
    
    system_prompt = """You are a research summarizer. Create a comprehensive summary of the research conducted.

Your summary should include:
1. Research question and approach
2. Key papers discovered and their relevance
3. Important findings and insights
4. Citation networks and relationships
5. Gaps or limitations in current research
6. Recommendations for further investigation

Provide a well-structured, academic-style summary."""

    user_prompt = f"""Research Context:
{json.dumps(research_context, indent=2, default=str)}

Generate a comprehensive research summary based on all the work conducted."""

    openai_client = _get_openai_client()
    response = await openai_client.chat.completions.create(
        model=LLM_MODEL,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt}
        ],
        temperature=0.2,
        max_tokens=SUMMARY_MAX_TOKENS
    )
    
    summary = _answer_text(response, "summary", SUMMARY_MAX_TOKENS)
    
    return {
        "success": True,
        "summary": summary,
        "research_stats": {
            "papers_analyzed": len(research_context.get("tool_results", [])),
            "iterations_completed": research_context.get("iteration", 0),
            "tools_used": len(set(
                result.get("tool", "") 
                for result in research_context.get("tool_results", [])
            ))
        }
    }