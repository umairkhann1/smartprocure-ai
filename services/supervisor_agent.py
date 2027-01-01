# -*- coding: utf-8 -*-
"""LangGraph Supervisor multi-agent workflow for SmartProcure AI.

Graph topology:
    START
      |
      v
    supervisor_router (intent classification -> selected_agents)
      |
      +--> inventory_agent  --+
      +--> procurement_agent -+--> (next selected agent or synthesizer)
      +--> supplier_agent   --+
                                  |
                                  v
                        supervisor_synthesizer (structured AIResponse)
                                  |
                                  v
                                 END
"""

import logging
from typing import Any, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph

from .ai_schemas import AIResponse, AgentName, SupervisorRoute, SynthesizedOutput
from .inventory_agent import _extract_text, run_inventory_agent
from .procurement_agent import run_procurement_agent
from .supplier_agent import run_supplier_agent

_logger = logging.getLogger(__name__)

VALID_AGENTS: tuple[AgentName, ...] = ("inventory", "procurement", "supplier")

ROUTER_SYSTEM_PROMPT = """You are the Supervisor Router for SmartProcure AI (Odoo 19).
Classify the user's question and select ONLY the specialist agent(s) needed:

- "inventory": product counts, stock quantities, low-stock/out-of-stock products,
  warehouse comparisons, stock movements, reordering rules.
- "procurement": purchase orders, PO totals/values, pending POs, replenishment
  priorities, what to buy/purchase this week.
- "supplier": suppliers/vendors, vendor contact details, which supplier provides
  a product, vendor price comparisons, lead times.

For multi-domain questions (e.g., "recommend suitable suppliers for low-stock products"),
select the relevant agents in logical order (e.g., ["inventory", "supplier"]).
Never select unnecessary agents.
"""

SYNTHESIZER_SYSTEM_PROMPT = """You are the SmartProcure AI Supervisor Synthesizer for Odoo 19.
Combine the specialist agent findings into one clear, executive-ready answer.

Rules:
- Strictly use ONLY facts, quantities, prices, and records reported by the specialist agents.
- NEVER fabricate or alter numbers, suppliers, stock levels, incoming quantities, or purchase order totals.
- Always preserve the warehouse scope (e.g., company-wide internal locations vs specific warehouse) so figures are never ambiguous.
- For procurement/replenishment reports, list zero-stock products FIRST, followed by other products below reorder levels. For EVERY recommended product include:
  - Product name and internal reference (SKU)
  - On-hand quantity and Incoming quantity
  - Reorder minimum and maximum (where configured)
  - Suggested replenishment quantity (and short formula/explanation)
  - Selected supplier, unit price, and lead time (if available)
  - Estimated total cost
  - Short reason why the product needs replenishment
- Do NOT claim any purchase orders were created, confirmed, or modified (read-only assistant).
- Format the answer cleanly with short headings or markdown bullets.
- Provide practical, read-only recommendations when relevant; otherwise return an empty list.
"""


class SupervisorState(TypedDict):
    question: str
    selected_agents: list[str]
    current_index: int
    routing_reasoning: str
    agent_outputs: dict[str, str]
    final_response: dict[str, Any]


def _keyword_route_fallback(question: str) -> SupervisorRoute:
    """Deterministic fallback router if structured LLM routing fails."""
    q = (question or "").lower()
    selected: list[AgentName] = []

    inv_kw = (
        "stock", "inventory", "warehouse", "out of stock", "low", "reorder",
        "movement", "move", "how many product", "available", "product count",
    )
    proc_kw = (
        "purchase", "po ", "po?", "order", "rfq", "pending", "replenish",
        "buy", "procure", "value", "total", "priorit", "this week",
    )
    sup_kw = (
        "supplier", "vendor", "provide", "pricelist", "lead time", "compare",
    )

    if any(k in q for k in inv_kw):
        selected.append("inventory")
    if any(k in q for k in proc_kw):
        selected.append("procurement")
    if any(k in q for k in sup_kw):
        selected.append("supplier")

    if not selected:
        selected = ["inventory"]

    return SupervisorRoute(
        selected_agents=selected,
        reasoning="Fallback keyword routing applied.",
    )


def _route_to_next_agent(state: SupervisorState) -> str:
    selected = state.get("selected_agents") or []
    idx = state.get("current_index", 0)
    if idx < len(selected):
        target = selected[idx]
        if target in VALID_AGENTS:
            return f"{target}_agent"
    return "supervisor_synthesizer"


def build_supervisor_graph(llm, env, collector: dict[str, Any]):
    """Compile and return the LangGraph supervisor state graph."""

    def supervisor_router(state: SupervisorState) -> dict[str, Any]:
        question = state["question"]
        try:
            router_llm = llm.with_structured_output(SupervisorRoute)
            decision = router_llm.invoke([
                SystemMessage(content=ROUTER_SYSTEM_PROMPT),
                HumanMessage(content=question),
            ])
            deduped = []
            for name in decision.selected_agents:
                if name in VALID_AGENTS and name not in deduped:
                    deduped.append(name)
            if not deduped:
                decision = _keyword_route_fallback(question)
                deduped = list(decision.selected_agents)
            return {
                "selected_agents": deduped,
                "current_index": 0,
                "routing_reasoning": decision.reasoning,
            }
        except Exception as exc:
            _logger.warning("Structured routing failed (%s); using keyword fallback.", type(exc).__name__)
            fallback = _keyword_route_fallback(question)
            return {
                "selected_agents": list(fallback.selected_agents),
                "current_index": 0,
                "routing_reasoning": fallback.reasoning,
            }

    def inventory_node(state: SupervisorState) -> dict[str, Any]:
        text = run_inventory_agent(llm, env, state["question"], collector)
        outputs = dict(state.get("agent_outputs") or {})
        outputs["inventory"] = text
        return {
            "agent_outputs": outputs,
            "current_index": state.get("current_index", 0) + 1,
        }

    def procurement_node(state: SupervisorState) -> dict[str, Any]:
        text = run_procurement_agent(llm, env, state["question"], collector)
        outputs = dict(state.get("agent_outputs") or {})
        outputs["procurement"] = text
        return {
            "agent_outputs": outputs,
            "current_index": state.get("current_index", 0) + 1,
        }

    def supplier_node(state: SupervisorState) -> dict[str, Any]:
        text = run_supplier_agent(llm, env, state["question"], collector)
        outputs = dict(state.get("agent_outputs") or {})
        outputs["supplier"] = text
        return {
            "agent_outputs": outputs,
            "current_index": state.get("current_index", 0) + 1,
        }

    def supervisor_synthesizer(state: SupervisorState) -> dict[str, Any]:
        outputs = state.get("agent_outputs") or {}
        used_labels = [name.capitalize() + " Agent" for name in state.get("selected_agents") or []]
        agent_used = ", ".join(used_labels) if used_labels else "Supervisor"

        # Single-agent fast path still synthesizes structured recommendations cleanly
        context_blocks = [
            f"### {name.capitalize()} Agent Output\n{text}"
            for name, text in outputs.items()
        ]
        user_payload = (
            f"User Question: {state['question']}\n\n"
            f"Specialist Findings:\n\n" + "\n\n".join(context_blocks)
        )

        try:
            synth_llm = llm.with_structured_output(SynthesizedOutput)
            synthesized = synth_llm.invoke([
                SystemMessage(content=SYNTHESIZER_SYSTEM_PROMPT),
                HumanMessage(content=user_payload),
            ])
            response = AIResponse(
                answer=synthesized.answer,
                agent_used=agent_used,
                success=True,
                data=collector,
                recommendations=synthesized.recommendations,
                error_message="",
            )
        except Exception as exc:
            _logger.warning("Structured synthesis fallback (%s).", type(exc).__name__)
            combined_text = "\n\n".join(
                text if len(outputs) == 1 else f"**{name.capitalize()} Agent**\n{text}"
                for name, text in outputs.items()
            )
            response = AIResponse(
                answer=_extract_text(combined_text) or "No data returned from specialist agents.",
                agent_used=agent_used,
                success=True,
                data=collector,
                recommendations=[],
                error_message="",
            )

        return {"final_response": response.model_dump()}

    graph = StateGraph(SupervisorState)
    graph.add_node("supervisor_router", supervisor_router)
    graph.add_node("inventory_agent", inventory_node)
    graph.add_node("procurement_agent", procurement_node)
    graph.add_node("supplier_agent", supplier_node)
    graph.add_node("supervisor_synthesizer", supervisor_synthesizer)

    graph.add_edge(START, "supervisor_router")

    routing_map = {
        "inventory_agent": "inventory_agent",
        "procurement_agent": "procurement_agent",
        "supplier_agent": "supplier_agent",
        "supervisor_synthesizer": "supervisor_synthesizer",
    }
    graph.add_conditional_edges("supervisor_router", _route_to_next_agent, routing_map)
    graph.add_conditional_edges("inventory_agent", _route_to_next_agent, routing_map)
    graph.add_conditional_edges("procurement_agent", _route_to_next_agent, routing_map)
    graph.add_conditional_edges("supplier_agent", _route_to_next_agent, routing_map)
    graph.add_edge("supervisor_synthesizer", END)

    return graph.compile()
