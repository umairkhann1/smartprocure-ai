# -*- coding: utf-8 -*-
"""Pydantic schemas for SmartProcure AI routing, tools, and structured responses."""

from typing import Any, Literal

from pydantic import BaseModel, Field

AgentName = Literal["inventory", "procurement", "supplier"]


class SupervisorRoute(BaseModel):
    """Structured routing decision emitted by the Supervisor Agent."""

    selected_agents: list[AgentName] = Field(
        ...,
        min_length=1,
        max_length=3,
        description=(
            "Ordered list of specialist agents needed to answer the user's question. "
            "Use only the agents required (do not include unnecessary agents)."
        ),
    )
    reasoning: str = Field(
        ...,
        description="Brief explanation of why these specialist agents were selected.",
    )


class SynthesizedOutput(BaseModel):
    """Structured final answer and recommendations from the Supervisor Synthesizer."""

    answer: str = Field(
        ...,
        description=(
            "Clear, concise business answer grounded strictly in the retrieved Odoo data. "
            "Use markdown bullets for lists. Never invent numbers, quantities, or prices."
        ),
    )
    recommendations: list[str] = Field(
        default_factory=list,
        description="Actionable read-only procurement/inventory recommendations derived from actual data.",
    )


class AIResponse(BaseModel):
    """Consistent structured response returned to the Odoo interface."""

    answer: str = Field(default="")
    agent_used: str = Field(default="Supervisor")
    success: bool = Field(default=True)
    data: dict[str, Any] = Field(default_factory=dict)
    recommendations: list[str] = Field(default_factory=list)
    error_message: str = Field(default="")
