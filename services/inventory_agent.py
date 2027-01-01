# -*- coding: utf-8 -*-
"""Inventory Specialist Agent built with LangGraph."""

from typing import Any

from langchain_core.messages import AIMessage
from langgraph.prebuilt import create_react_agent

from .ai_tools import build_inventory_tools

INVENTORY_SYSTEM_PROMPT = """You are the SmartProcure AI Inventory Specialist for Odoo 19.
Your responsibilities:
- Retrieve product counts, search products, and check stock levels.
- Identify low-stock and out-of-stock products.
- Analyze inventory across warehouses.
- Review recent stock movements and reordering rules.

Rules:
- ALWAYS call the appropriate read-only Odoo tool before answering.
- Always state the warehouse scope (e.g., All Internal Locations vs a specific warehouse) when quoting stock quantities.
- Report on-hand, incoming, outgoing, and forecasted quantities strictly from tool outputs.
- NEVER invent stock quantities, product names, or warehouse figures.
- Clearly report if no matching records are found or if access is denied.
- Keep your summary concise, factual, and structured with bullet points.
"""


def build_inventory_agent(llm, env, collector: dict[str, Any]):
    """Create the Inventory specialist LangGraph agent."""
    tools = build_inventory_tools(env, collector)
    return create_react_agent(
        model=llm,
        tools=tools,
        prompt=INVENTORY_SYSTEM_PROMPT,
        name="inventory_agent",
    )


def run_inventory_agent(llm, env, question: str, collector: dict[str, Any]) -> str:
    """Execute the Inventory specialist agent and return its final text message."""
    agent = build_inventory_agent(llm, env, collector)
    result = agent.invoke({"messages": [("user", question)]})
    for msg in reversed(result.get("messages", [])):
        if isinstance(msg, AIMessage) and msg.content:
            return _extract_text(msg.content)
    return "Inventory agent completed without producing a text summary."


def _extract_text(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("text"):
                parts.append(str(item["text"]))
        return "\n".join(parts).strip()
    return str(content).strip()
