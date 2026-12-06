"""LangGraph workflow that writes an investigator case report.

    gather_facts -> retrieve_playbooks -> draft -> verify --(issues, retry)--> draft
                                                       \\--(ok / give up)--> END

* gather_facts: pulls the transaction / ring, payer and payee profiles via tools.
* retrieve_playbooks: RAG search built from the alert's own signals.
* draft: LLM (Groq) with a grounded prompt - or a deterministic template when no LLM.
* verify: guardrail. Every account / transaction / ring ID in the draft must exist
  in the facts, and all required sections must be present. One retry with the
  problems listed; if the LLM still fails, the template report is used instead.
"""

from __future__ import annotations

import json
import re
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from .backend import Backend
from .prompts import REPORT_RETRY, REPORT_SYSTEM, REPORT_USER

SECTIONS = ["## Summary", "## Key evidence", "## Network view", "## Recommended actions", "## Open questions"]
ID_PATTERN = re.compile(r"\b(?:[UXYCM]\d{3,5}|R\d{3}|T\d{7}|MAN-[0-9A-F]{10}|D\d{6})\b")


class ReportState(TypedDict, total=False):
    subject_type: str
    subject_id: str
    facts: dict
    passages: list[dict]
    draft: str
    issues: list[str]
    attempts: int
    mode: str
    report: str
    steps: list[str]


def _inr(x) -> str:
    x = float(x or 0)
    s = f"{int(round(x))}"
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        head = ",".join([head[max(i - 2, 0):i] for i in range(len(head), 0, -2)][::-1])
        s = f"{head},{tail}"
    return f"Rs {s}"


def _slim_ring(ring: dict | None) -> dict | None:
    if not ring:
        return None
    members = [n for n in ring.get("graph", {}).get("nodes", []) if n["role"] != "victim"]
    return {k: ring.get(k) for k in ("ring_id", "pattern", "size", "victims", "suspicious_amount",
                                     "device_links", "first_seen", "last_seen", "top_receiver")} | {
        "members": [{"account_id": n["id"], "role": n["role"], "received": n["received"]} for n in members][:15],
        "cycles": ring.get("cycles", [])[:3],
    }


def _slim_account(acc: dict | None) -> dict | None:
    if not acc:
        return None
    return {k: acc.get(k) for k in ("account_id", "payments_sent", "devices", "cities", "distinct_payees",
                                    "suspicious_role", "ring_id", "recent_flagged", "recent_total")}


def build_report_graph(backend: Backend, llm=None):
    def gather_facts(state: ReportState) -> ReportState:
        kind, sid = state["subject_type"], state["subject_id"]
        facts: dict = {"subject_type": kind, "subject_id": sid}
        if kind == "transaction":
            txn = backend.transaction(sid)
            if not txn:
                facts["error"] = f"transaction {sid} not found"
            else:
                facts["transaction"] = {k: txn.get(k) for k in ("txn_id", "timestamp", "payer_id", "payee_id",
                                                                "payee_type", "amount", "channel", "device_id",
                                                                "city", "note", "score", "decision")}
                facts["model_reasons"] = txn.get("reasons", [])
                facts["payer"] = _slim_account(backend.account(txn["payer_id"]))
                payee = backend.account(txn["payee_id"])
                facts["payee"] = _slim_account(payee)
                ring_id = (payee or {}).get("ring_id") or (facts["payer"] or {}).get("ring_id")
                facts["ring"] = _slim_ring(backend.ring(ring_id)) if ring_id else None
        else:
            ring = backend.ring(sid)
            if not ring:
                facts["error"] = f"ring {sid} not found"
            else:
                facts["ring"] = _slim_ring(ring)
                top = ring.get("top_receiver")
                facts["top_receiver_profile"] = _slim_account(backend.account(top)) if top else None
        return {"facts": facts, "attempts": 0, "steps": ["gather_facts"]}

    def retrieve(state: ReportState) -> ReportState:
        f = state["facts"]
        terms = []
        if f.get("transaction"):
            t = f["transaction"]
            feats = {r.get("feature") for r in f.get("model_reasons", [])}
            payee_role = (f.get("payee") or {}).get("suspicious_role")
            if t.get("channel") == "collect" or "note_risk" in feats:
                terms.append("collect request scam pretext note immediate actions")
            if feats & {"new_device", "device_n_accounts", "new_city", "out_cnt_10m", "out_cnt_1h",
                        "out_log_amt_1h", "amount_z"}:
                terms.append("account takeover new device burst immediate actions")
            if payee_role in ("mule", "cashout") or feats & {"payee_out_in_ratio_24h", "payee_in_distinct_payers_24h",
                                                               "payer_passthrough_ratio", "closest_recent_in_gap"}:
                terms.append("money mule receives and forwards immediate actions")
            terms.append("standard steps for any alert escalation")
        if f.get("ring"):
            terms += ["money cycling round-tripping loop turnover immediate actions"
                      if f["ring"]["pattern"] == "money_cycling"
                      else "money mule network cash-out ring immediate actions"]
        # one search per suspected scenario, so a mixed alert gets guidance for each
        passages = [p for term in (terms or ["investigating an alert"]) for p in backend.search_playbooks(term, 2)]
        seen, unique = set(), []
        for p in passages:
            if p["id"] not in seen:
                seen.add(p["id"])
                unique.append(p)
        return {"passages": unique, "steps": state["steps"] + ["retrieve_playbooks"]}

    def draft(state: ReportState) -> ReportState:
        attempts = state.get("attempts", 0) + 1
        if llm is None or state["facts"].get("error"):
            return {"draft": template_report(state), "mode": "template", "attempts": attempts,
                    "steps": state["steps"] + ["draft:template"]}
        from langchain_core.messages import HumanMessage, SystemMessage

        passages = "\n\n".join(f"[{p['id']}] {p['text']}" for p in state["passages"])
        subject = f"{state['subject_type']} {state['subject_id']}"
        messages = [SystemMessage(REPORT_SYSTEM),
                    HumanMessage(REPORT_USER.format(subject=subject, facts=json.dumps(state["facts"], default=str,
                                                                                    indent=1), passages=passages))]
        if state.get("issues"):
            messages.append(HumanMessage(REPORT_RETRY.format(issues="; ".join(state["issues"]))))
        content = llm.invoke(messages).content
        return {"draft": content if isinstance(content, str) else str(content), "mode": "llm",
                "attempts": attempts, "steps": state["steps"] + [f"draft:llm#{attempts}"]}

    def verify(state: ReportState) -> ReportState:
        known = set(ID_PATTERN.findall(json.dumps(state["facts"], default=str)))
        cited_ok = {p["id"] for p in state["passages"]}
        issues = [f"unknown id {i}" for i in sorted(set(ID_PATTERN.findall(state["draft"])) - known)]
        issues += [f"missing section {s}" for s in SECTIONS if s not in state["draft"]]
        bad_cites = set(re.findall(r"\[(\d\d_[a-z_]+#\d+)\]", state["draft"])) - cited_ok
        issues += [f"citation not in provided passages: {c}" for c in sorted(bad_cites)]
        out: ReportState = {"issues": issues, "steps": state["steps"] + [f"verify:{'ok' if not issues else 'issues'}"]}
        if not issues or state["mode"] != "llm":
            out["report"] = state["draft"]
        elif state["attempts"] >= 2:
            out["report"] = template_report(state)
            out["mode"] = "template (LLM draft failed verification)"
        return out

    def route(state: ReportState) -> str:
        if state.get("report"):
            return "done"
        return "retry"

    g = StateGraph(ReportState)
    g.add_node("gather_facts", gather_facts)
    g.add_node("retrieve_playbooks", retrieve)
    g.add_node("draft", draft)
    g.add_node("verify", verify)
    g.add_edge(START, "gather_facts")
    g.add_edge("gather_facts", "retrieve_playbooks")
    g.add_edge("retrieve_playbooks", "draft")
    g.add_edge("draft", "verify")
    g.add_conditional_edges("verify", route, {"done": END, "retry": "draft"})
    return g.compile()


def template_report(state: ReportState) -> str:
    """Deterministic report from the same facts and passages (used without an LLM)."""
    f, passages = state["facts"], state.get("passages", [])
    if f.get("error"):
        return f"## Summary\n{f['error']}.\n\n## Key evidence\n- None.\n\n## Network view\nNo ring link found.\n\n" \
               "## Recommended actions\n1. Check the ID and try again.\n\n## Open questions\n- None."
    lines = []
    ring = f.get("ring")
    if f.get("transaction"):
        t = f["transaction"]
        lines.append("## Summary")
        lines.append(f"Payment {t['txn_id']} of {_inr(t['amount'])} from {t['payer_id']} to {t['payee_id']} "
                     f"via {t['channel']} was scored {float(t['score'] or 0):.1%} fraud probability and given "
                     f"**{t['decision']}**. This is a suspected fraud pending customer confirmation.")
        lines.append("\n## Key evidence")
        for r in f.get("model_reasons", [])[:4]:
            lines.append(f"- {r['reason']}: {r.get('detail', '')}")
        if t.get("note"):
            lines.append(f'- Payment note: "{t["note"]}"')
        if f.get("payee"):
            p = f["payee"]
            lines.append(f"- Payee {p['account_id']}: suspected role {p.get('suspicious_role') or 'none'}, "
                         f"{p.get('recent_flagged', 0)} of {p.get('recent_total', 0)} recent payments flagged")
    else:
        lines.append("## Summary")
        lines.append(f"Ring {ring['ring_id']} is a suspected {ring['pattern'].replace('_', ' ')} of {ring['size']} "
                     f"accounts that received {_inr(ring['suspicious_amount'])} in suspicious payments from "
                     f"{ring['victims']} victims between {ring['first_seen']} and {ring['last_seen']}.")
        lines.append("\n## Key evidence")
        for m in ring["members"][:6]:
            lines.append(f"- {m['account_id']} ({m['role']}): received {_inr(m['received'])}")
        lines.append(f"- Shared-phone links inside the ring: {ring.get('device_links', 0)}")
    lines.append("\n## Network view")
    if ring:
        roles = {}
        for m in ring["members"]:
            roles.setdefault(m["role"], []).append(m["account_id"])
        lines.append(f"Ring {ring['ring_id']} ({ring['pattern']}): " + "; ".join(
            f"{role}s: {', '.join(ids[:6])}" for role, ids in roles.items()) + f"; victims: {ring['victims']}.")
        if ring.get("cycles"):
            lines.append("Money loop: " + " -> ".join(ring["cycles"][0] + [ring["cycles"][0][0]]))
    else:
        lines.append("No ring link found.")
    lines.append("\n## Recommended actions")
    actions = [p for p in passages if "action" in p["section"].lower()] or passages
    n = 1
    for p in actions[:2]:
        steps = re.findall(r"^\d+\.\s+(.+)$", p["text"], re.M)[:3]
        for s in steps:
            lines.append(f"{n}. {s} [{p['id']}]")
            n += 1
    lines.append("\n## Open questions")
    if f.get("transaction"):
        lines.append("- Has the customer confirmed whether they made or approved this payment?")
        lines.append("- Are funds still in the receiving account (can a hold or recall succeed)?")
    else:
        lines.append("- Do the ring accounts share KYC details (address, introducer, opening date)?")
        lines.append("- How much money is still sitting in the ring's accounts?")
        lines.append("- Are any ring accounts linked to loan or credit-limit applications?")
    return "\n".join(lines)


def write_case_report(backend: Backend, subject_type: str, subject_id: str, llm=None) -> dict:
    graph = build_report_graph(backend, llm)
    final = graph.invoke({"subject_type": subject_type, "subject_id": subject_id})
    return {"subject_type": subject_type, "subject_id": subject_id, "mode": final["mode"],
            "report": final["report"], "steps": final["steps"], "issues": final.get("issues", []),
            "sources": [{k: p[k] for k in ("id", "title", "section", "score")} for p in final["passages"]]}
