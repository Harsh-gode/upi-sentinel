"""AI copilot tests. A scripted fake chat model replaces Groq, so these run offline and deterministically."""

import asyncio

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from sentinel.copilot.agent import ask
from sentinel.copilot.knowledge import KnowledgeBase, load_chunks
from sentinel.copilot.mcp_server import build_server
from sentinel.copilot.report import write_case_report


class ScriptedLLM(BaseChatModel):
    """Returns pre-written AIMessages in order; records what it was sent."""

    responses: list
    seen: list = []

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.seen.append(messages)
        msg = self.responses.pop(0)
        return ChatResult(generations=[ChatGeneration(message=msg if isinstance(msg, AIMessage) else AIMessage(msg))])


KB = KnowledgeBase()

TXN = {"txn_id": "T0123456", "timestamp": "2026-11-25 10:00:00", "payer_id": "U00042", "payee_id": "X0101",
       "payee_type": "user", "amount": 8999.0, "channel": "collect", "device_id": "D000042", "city": "Pune",
       "note": "kyc update charges urgent", "score": 0.91, "decision": "BLOCK",
       "reasons": [{"feature": "note_risk", "reason": "scam-like payment note",
                    "detail": '"kyc update charges urgent" (97% scam-like)', "impact": 3.1}]}
RING = {"ring_id": "R001", "pattern": "mule_network", "size": 3, "victims": 12, "suspicious_amount": 245000.0,
        "device_links": 2, "first_seen": "2026-11-22", "last_seen": "2026-11-25", "top_receiver": "C01",
        "cycles": [], "roles": {"X0101": "mule", "X0102": "mule", "C01": "cashout"},
        "graph": {"nodes": [{"id": "X0101", "role": "mule", "received": 120000.0},
                            {"id": "X0102", "role": "mule", "received": 80000.0},
                            {"id": "C01", "role": "cashout", "received": 190000.0}], "links": []}}


class StubBackend:
    def transaction(self, txn_id):
        return TXN if txn_id == TXN["txn_id"] else None

    def account(self, account_id):
        ring = "R001" if account_id in RING["roles"] else None
        return {"account_id": account_id, "payments_sent": 40, "devices": 1, "cities": ["Pune"],
                "distinct_payees": 9, "suspicious_role": RING["roles"].get(account_id), "ring_id": ring,
                "recent_flagged": 5 if ring else 0, "recent_total": 6, "recent": []}

    def ring(self, ring_id):
        return RING if ring_id == "R001" else None

    def rings(self, limit=10):
        return [RING]

    def alerts(self, limit=10):
        return [TXN]

    def stats(self):
        return {"scored": 100, "decisions": {"BLOCK": 3}}

    def report(self, name):
        return [{"channel": "collect", "fraud_rate_pct": 1.2}]

    def search_playbooks(self, query, k=4):
        return KB.search(query, k)


GOOD = """## Summary
Suspected collect-request scam: U00042 approved Rs 8,999 to X0101, a mule in ring R001.
## Key evidence
- Note "kyc update charges urgent"
## Network view
X0101 is a mule in R001 with C01 as cash-out.
## Recommended actions
1. Raise a recall request immediately [02_collect_request_scams#3]
## Open questions
- Did the customer approve knowingly?"""


def test_knowledge_base_retrieves_the_right_playbook():
    assert len(load_chunks()) >= 20
    top = KB.search("customer approved a collect request with a KYC fee note", 1)[0]
    assert top["doc"] == "02_collect_request_scams"
    assert KB.search("accounts paying each other in a loop to inflate turnover", 1)[0]["doc"] == "04_money_cycling"


def test_template_report_without_llm_is_grounded():
    out = write_case_report(StubBackend(), "transaction", "T0123456", llm=None)
    assert out["mode"] == "template" and out["issues"] == []
    for section in ("## Summary", "## Recommended actions", "## Network view"):
        assert section in out["report"]
    assert "Rs 8,999" in out["report"] and "R001" in out["report"]
    assert any(s["id"].startswith("02_collect_request_scams") for s in out["sources"])


def test_llm_report_passes_verification():
    llm = ScriptedLLM(responses=[GOOD])
    out = write_case_report(StubBackend(), "transaction", "T0123456", llm=llm)
    assert out["mode"] == "llm" and out["steps"][-1] == "verify:ok"
    prompt = "\n".join(m.content for m in llm.seen[-1])
    assert "kyc update charges" in prompt and "[02_collect_request_scams#3]" in prompt  # facts + RAG passages sent


def test_hallucinated_ids_trigger_retry_then_fallback():
    bad = GOOD.replace("X0101 is a mule", "X9999 is a mule")  # X9999 is not in the facts
    llm = ScriptedLLM(responses=[bad, bad])
    out = write_case_report(StubBackend(), "transaction", "T0123456", llm=llm)
    assert "draft:llm#2" in out["steps"]
    assert out["mode"].startswith("template") and "X9999" not in out["report"]

    llm = ScriptedLLM(responses=[bad, GOOD])  # fixed on retry
    out = write_case_report(StubBackend(), "transaction", "T0123456", llm=llm)
    assert out["mode"] == "llm" and "X9999" not in out["report"]
    assert any("unknown id X9999" in m.content for m in llm.seen[-1])  # retry prompt lists the problem


def test_ring_report_template():
    out = write_case_report(StubBackend(), "ring", "R001")
    assert "Rs 2,45,000" in out["report"] and "C01" in out["report"]
    assert any(s["id"].startswith("03_money_mules") for s in out["sources"])


def test_agent_calls_tools_and_answers():
    llm = ScriptedLLM(responses=[
        AIMessage("", tool_calls=[{"name": "get_recent_alerts", "args": {"limit": 5}, "id": "c1"},
                                  {"name": "search_playbooks", "args": {"query": "collect scam"}, "id": "c2"}]),
        AIMessage("The latest alert T0123456 is a suspected collect scam; recall it [02_collect_request_scams#3]."),
    ])
    out = ask(StubBackend(), llm, "What is the latest alert and what should I do?")
    assert [c["tool"] for c in out["tool_calls"]] == ["get_recent_alerts", "search_playbooks"]
    assert "T0123456" in out["tool_calls"][0]["result_preview"]
    assert "T0123456" in out["answer"]


def test_mcp_server_exposes_tools():
    server = build_server(StubBackend())
    names = {t.name for t in asyncio.run(server.list_tools())}
    assert {"recent_alerts", "transaction", "account", "fraud_rings", "fraud_ring", "sql_report",
            "search_playbooks"} <= names
    res = asyncio.run(server.call_tool("transaction", {"txn_id": "T0123456"}))
    assert not res.is_error and "X0101" in res.content[0].text
    res = asyncio.run(server.call_tool("sql_report", {"name": "drop_tables"}))
    assert "choose one of" in res.content[0].text
