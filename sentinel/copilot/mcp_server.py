"""MCP server: lets any MCP client (Claude Desktop, IDE agents, ...) investigate fraud
through UPI Sentinel's live API.

Run the API first (`make serve`), then point your MCP client at:

    python -m sentinel.copilot.mcp_server            # stdio transport
    SENTINEL_API_URL=http://localhost:8000            # optional, default shown

Claude Desktop config (claude_desktop_config.json):

    {"mcpServers": {"upi-sentinel": {
        "command": "python", "args": ["-m", "sentinel.copilot.mcp_server"],
        "cwd": "/path/to/upi-sentinel"}}}
"""

from __future__ import annotations

import os

from mcp.server.mcpserver import MCPServer

from .agent import REPORTS
from .backend import Backend, HttpBackend


def build_server(backend: Backend) -> MCPServer:
    server = MCPServer(
        name="upi-sentinel",
        instructions="Tools for investigating UPI fraud: live alerts, payments, accounts, fraud rings, "
                     "SQL reports and investigation playbooks. Amounts are in Indian rupees.",
    )

    @server.tool(description="Most recent flagged (REVIEW/BLOCK) payments with their top reason.")
    def recent_alerts(limit: int = 10) -> list[dict]:
        return [{k: a.get(k) for k in ("txn_id", "timestamp", "payer_id", "payee_id", "amount", "channel",
                                        "note", "decision", "score")}
                | {"top_reason": (a.get("reasons") or [{}])[0].get("reason")} for a in backend.alerts(min(limit, 50))]

    @server.tool(description="One scored payment with model reasons (SHAP).")
    def transaction(txn_id: str) -> dict:
        return backend.transaction(txn_id) or {"error": f"transaction {txn_id} not found"}

    @server.tool(description="Account profile: activity, devices, suspected role, ring, recent payments.")
    def account(account_id: str) -> dict:
        return backend.account(account_id) or {"error": f"account {account_id} not found"}

    @server.tool(description="Detected fraud rings, largest suspicious amount first.")
    def fraud_rings(limit: int = 10) -> list[dict]:
        return [{k: v for k, v in r.items() if k not in ("graph", "victim_ids")} for r in backend.rings(limit)]

    @server.tool(description="One fraud ring with members, roles and money flows.")
    def fraud_ring(ring_id: str) -> dict:
        return backend.ring(ring_id) or {"error": f"ring {ring_id} not found"}

    @server.tool(description="Run a saved SQL report: " + ", ".join(REPORTS))
    def sql_report(name: str) -> list[dict] | dict:
        if name not in REPORTS:
            return {"error": f"choose one of {REPORTS}"}
        rows = backend.report(name)
        return rows if rows is not None else {"error": "database not configured"}

    @server.tool(description="Search the fraud investigation playbooks (RAG); cite passage ids.")
    def search_playbooks(query: str, k: int = 4) -> list[dict]:
        return backend.search_playbooks(query, k)

    return server


def main():
    build_server(HttpBackend(os.getenv("SENTINEL_API_URL", "http://localhost:8000"))).run("stdio")


if __name__ == "__main__":
    main()
