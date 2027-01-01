# -*- coding: utf-8 -*-
"""Public entry point for executing the SmartProcure AI multi-agent assistant."""

import logging
from typing import Any

from .ai_config import AIConfigurationError, build_gemini_llm, load_ai_config, sanitize_error_text
from .ai_schemas import AIResponse

_logger = logging.getLogger(__name__)


def _classify_exception_message(exc: Exception) -> str:
    raw = sanitize_error_text(str(exc))
    low = raw.lower()

    if "api_key" in low or "api key" in low or "unauthenticated" in low or "401" in low or "permission_denied" in low:
        return "Invalid or unauthorized Gemini API key. Verify GEMINI_API_KEY in smartprocure_ai/.env."
    if "timeout" in low or "timed out" in low or "deadline" in low:
        return "The request to Google Gemini timed out. Please try again in a moment."
    if "connection" in low or "network" in low or "unreachable" in low or "dns" in low:
        return "Could not connect to the Google Gemini API. Check internet connectivity and try again."
    if "quota" in low or "rate limit" in low or "429" in low or "resource_exhausted" in low:
        return "Gemini API rate limit or quota exceeded. Please wait and try again."
    if "not found" in low and "model" in low:
        return "The configured GEMINI_MODEL was not found or is unavailable. Check GEMINI_MODEL in .env."
    return f"AI workflow failed: {type(exc).__name__}"


def run_procurement_assistant(env, question: str) -> dict[str, Any]:
    """Run the LangGraph supervisor workflow against the caller's Odoo env.

    Returns a JSON-serializable dict matching the `AIResponse` Pydantic schema.
    """
    cleaned = (question or "").strip()
    if not cleaned:
        return AIResponse(
            success=False,
            agent_used="Supervisor",
            error_message="Question cannot be empty.",
        ).model_dump()

    try:
        config = load_ai_config()
    except AIConfigurationError as exc:
        return AIResponse(
            success=False,
            agent_used="Configuration",
            error_message=str(exc),
        ).model_dump()

    collector: dict[str, Any] = {}
    try:
        from .supervisor_agent import build_supervisor_graph

        llm = build_gemini_llm(config)
        graph = build_supervisor_graph(llm, env, collector)
        initial_state = {
            "question": cleaned,
            "selected_agents": [],
            "current_index": 0,
            "routing_reasoning": "",
            "agent_outputs": {},
            "final_response": {},
        }
        result_state = graph.invoke(initial_state)
        final_payload = result_state.get("final_response")
        if isinstance(final_payload, dict) and final_payload:
            validated = AIResponse.model_validate(final_payload)
            return validated.model_dump()

        return AIResponse(
            success=False,
            agent_used="Supervisor",
            data=collector,
            error_message="The AI workflow completed without returning a structured response.",
        ).model_dump()

    except ImportError as exc:
        _logger.warning("Missing AI dependency during execution: %s", exc)
        return AIResponse(
            success=False,
            agent_used="System",
            error_message=(
                "Missing required AI Python dependency. "
                "Install requirements-ai.txt into the Odoo virtual environment."
            ),
        ).model_dump()
    except Exception as exc:
        safe_msg = sanitize_error_text(str(exc))
        _logger.error("SmartProcure AI error (%s): %s", type(exc).__name__, safe_msg)
        return AIResponse(
            success=False,
            agent_used="Supervisor",
            data=collector,
            error_message=_classify_exception_message(exc),
        ).model_dump()
