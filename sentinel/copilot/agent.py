"""Tool-calling investigator agent (LangGraph + LangChain tools).

    agent --(tool calls?)--> tools --> agent --> ... --> final answer

The LLM decides which tools to call (alerts, transactions, accounts, rings,
SQL reports, playbook search) and answers from what they return.
"""

from __future__ import annotations

import json

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition

from .backend import Backend
from .prompts import AGENT_SYSTEM

REPORTS = ["fraud_by_hour", "channel_risk", "top_risky_payees", "model_performance", "daily_summary",
           "shared_devices"]


def _dump(obj, limit: int = 6000) -> str:
    out = json.dumps(obj, default=str)
    return out if len(out) <= limit else out[:limit] + "... (truncated)"


def make_tools(backend: Backend) -> list:
    @tool
    def get_recent_alerts(limit: int = 10) -> str:
        """Most recent REVIEW/BLOCK payments with their top reasons."""
        alerts = backend.alerts(min(limit, 30))
        return _dump([{k: a.get(k) for k in ("txn_id", "timestamp", "payer_id", "payee_id", "amount", "channel",
                                              "note", "decision", "score")}
                      | {"top_reason": (a.get("reasons") or [{}])[0].get("reason")} for a in alerts])

    @tool
    def get_transaction(txn_id: str) -> str:
        """Full details of one scored payment, including model reasons."""
        return _dump(backend.transaction(txn_id) or {"error": f"transaction {txn_id} not found"})

    @tool
    def get_account(account_id: str) -> str:
        """Profile of an account: activity, devices, suspected role, ring membership, recent payments."""
        return _dump(backend.account(account_id) or {"error": f"account {account_id} not found"})

    @tool
    def list_fraud_rings(limit: int = 10) -> str:
        """Detected fraud rings, largest suspicious amount first."""
        return _dump([{k: r.get(k) for k in ("ring_id", "pattern", "size", "victims", "suspicious_amount",
                                             "first_seen", "last_seen")} for r in backend.rings(limit)])

    @tool
    def get_fraud_ring(ring_id: str) -> str:
        """One fraud ring: members, roles, victims, money loops."""
        ring = backend.ring(ring_id)
        if ring:
            ring = {k: v for k, v in ring.items() if k != "graph"}
        return _dump(ring or {"error": f"ring {ring_id} not found"})

    @tool
    def get_live_stats() -> str:
        """Counts of payments scored, decisions, money blocked and latency."""
        return _dump(backend.stats())

    @tool
    def run_sql_report(name: str) -> str:
        """Run a saved SQL report on the PostgreSQL warehouse. name is one of: fraud_by_hour, channel_risk,
        top_risky_payees, model_performance, daily_summary, shared_devices."""
        if name not in REPORTS:
            return f"unknown report; choose one of {REPORTS}"
        rows = backend.report(name)
        return _dump(rows) if rows is not None else "database not configured"

    @tool
    def search_playbooks(query: str) -> str:
        """Search the fraud investigation playbooks (RAG). Returns passages with ids to cite."""
        return _dump([{"id": p["id"], "section": p["section"], "text": p["text"]}
                      for p in backend.search_playbooks(query, 3)])

    return [get_recent_alerts, get_transaction, get_account, list_fraud_rings, get_fraud_ring,
            get_live_stats, run_sql_report, search_playbooks]


def build_agent(backend: Backend, llm):
    tools = make_tools(backend)
    model = llm.bind_tools(tools)

    def agent(state: MessagesState):
        return {"messages": [model.invoke([SystemMessage(AGENT_SYSTEM), *state["messages"]])]}

    g = StateGraph(MessagesState)
    g.add_node("agent", agent)
    g.add_node("tools", ToolNode(tools))
    g.add_edge(START, "agent")
    g.add_conditional_edges("agent", tools_condition, {"tools": "tools", END: END})
    g.add_edge("tools", "agent")
    return g.compile()


def ask(backend: Backend, llm, question: str, max_steps: int = 8) -> dict:
    graph = build_agent(backend, llm)
    final = graph.invoke({"messages": [HumanMessage(question)]}, {"recursion_limit": 2 * max_steps + 1})
    calls, by_id = [], {}
    for m in final["messages"]:
        if isinstance(m, AIMessage):
            for c in m.tool_calls or []:
                by_id[c["id"]] = {"tool": c["name"], "args": c["args"]}
                calls.append(by_id[c["id"]])
        elif isinstance(m, ToolMessage) and m.tool_call_id in by_id:
            by_id[m.tool_call_id]["result_preview"] = str(m.content)[:200]
    answer = final["messages"][-1].content
    return {"answer": answer if isinstance(answer, str) else str(answer), "tool_calls": calls}
