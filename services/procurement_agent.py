# -*- coding: utf-8 -*-
"""Procurement Specialist Agent built with LangGraph."""

from typing import Any

from langchain_core.messages import AIMessage
from langgraph.prebuilt import create_react_agent

from .ai_tools import build_procurement_tools
from .inventory_agent import _extract_text

PROCUREMENT_SYSTEM_PROMPT = """You are the SmartProcure AI Procurement Specialist for Odoo 19.
Your responsibilities:
- Retrieve purchase orders, line details, and pending orders.
- Summarize purchase order values and counts strictly from tool results.
- Analyze replenishment needs and recommend procurement priorities and quantities.

Rules:
- ALWAYS call the appropriate read-only Odoo tool before answering.
- NEVER invent or manually recalculate stock quantities, incoming quantities, prices, or totals.
- Always state the warehouse scope returned by the tool (e.g., warehouse-specific orderpoint vs all internal locations).
- When reporting procurement recommendations, prioritize zero-stock products FIRST, then products below reorder level, and include for EVERY product:
  - Product name and internal reference (SKU)
  - On-hand quantity and Incoming quantity (and outgoing if non-zero)
  - Reorder min and max (where configured)
  - Suggested replenishment quantity and its calculation explanation
  - Selected supplier, unit price, lead time (days), and MOQ note if not met
  - Estimated total cost
  - Short reason why replenishment is needed
- You are strictly READ-ONLY: recommend actions, never claim to have created or confirmed an order.
- Keep your summary concise, factual, and structured with bullet points.
"""


def build_procurement_agent(llm, env, collector: dict[str, Any]):
    """Create the Procurement specialist LangGraph agent."""
    tools = build_procurement_tools(env, collector)
    return create_react_agent(
        model=llm,
        tools=tools,
        prompt=PROCUREMENT_SYSTEM_PROMPT,
        name="procurement_agent",
    )


def run_procurement_agent(llm, env, question: str, collector: dict[str, Any]) -> str:
    """Execute the Procurement specialist agent and return its final text message."""
    agent = build_procurement_agent(llm, env, collector)
    result = agent.invoke({"messages": [("user", question)]})
    for msg in reversed(result.get("messages", [])):
        if isinstance(msg, AIMessage) and msg.content:
            return _extract_text(msg.content)
    return "Procurement agent completed without producing a text summary."
