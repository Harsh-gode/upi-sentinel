"""Where the copilot gets its facts.

The same tools run in two places:
* inside the API process (LocalBackend, reads in-memory state directly), and
* inside the MCP server, a separate process (HttpBackend, calls the REST API).
"""

from __future__ import annotations

from typing import Protocol

import httpx


class Backend(Protocol):
    def transaction(self, txn_id: str) -> dict | None: ...
    def account(self, account_id: str) -> dict | None: ...
    def ring(self, ring_id: str) -> dict | None: ...
    def rings(self, limit: int = 10) -> list[dict]: ...
    def alerts(self, limit: int = 10) -> list[dict]: ...
    def stats(self) -> dict: ...
    def report(self, name: str) -> list[dict] | None: ...
    def search_playbooks(self, query: str, k: int = 4) -> list[dict]: ...


class HttpBackend:
    def __init__(self, base_url: str = "http://localhost:8000", timeout: float = 30):
        self.client = httpx.Client(base_url=base_url, timeout=timeout)

    def _get(self, path: str, **params):
        r = self.client.get(path, params=params or None)
        if r.status_code in (404, 503):
            return None
        r.raise_for_status()
        return r.json()

    def transaction(self, txn_id):
        return self._get(f"/transactions/{txn_id}")

    def account(self, account_id):
        return self._get(f"/accounts/{account_id}")

    def ring(self, ring_id):
        return self._get(f"/rings/{ring_id}")

    def rings(self, limit=10):
        return (self._get("/rings", limit=limit) or {}).get("rings", [])

    def alerts(self, limit=10):
        return self._get("/alerts", limit=limit) or []

    def stats(self):
        return self._get("/stats") or {}

    def report(self, name):
        out = self._get(f"/analytics/{name}")
        return None if out is None else out["rows"]

    def search_playbooks(self, query, k=4):
        return self._get("/copilot/search", q=query, k=k) or []
