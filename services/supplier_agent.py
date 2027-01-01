# -*- coding: utf-8 -*-
"""Supplier Specialist Agent built with LangGraph."""

from typing import Any

from langchain_core.messages import AIMessage
from langgraph.prebuilt import create_react_agent

from .ai_tools import build_supplier_tools
from .inventory_agent import _extract_text

SUPPLIER_SYSTEM_PROMPT = """You are the SmartProcure AI Supplier Specialist for Odoo 19.
Your responsibilities:
- Search registered suppliers (vendors).
- Retrieve supplier details and supplied product lists.
- Find suppliers linked to specific products via Odoo vendor pricelists.
- Compare supplier prices, minimum quantities, and lead times.

Rules:
- ALWAYS call the appropriate read-only Odoo tool before answering.
- NEVER invent supplier names, prices, lead times, or product relationships.
- Clearly note when a product has no vendor pricelist entries configured.
- Keep your summary concise, factual, and structured with bullet points.
"""


def build_supplier_agent(llm, env, collector: dict[str, Any]):
    """Create the Supplier specialist LangGraph agent."""
    tools = build_supplier_tools(env, collector)
    return create_react_agent(
        model=llm,
        tools=tools,
        prompt=SUPPLIER_SYSTEM_PROMPT,
        name="supplier_agent",
    )


def run_supplier_agent(llm, env, question: str, collector: dict[str, Any]) -> str:
    """Execute the Supplier specialist agent and return its final text message."""
    agent = build_supplier_agent(llm, env, collector)
    result = agent.invoke({"messages": [("user", question)]})
    for msg in reversed(result.get("messages", [])):
        if isinstance(msg, AIMessage) and msg.content:
            return _extract_text(msg.content)
    return "Supplier agent completed without producing a text summary."
