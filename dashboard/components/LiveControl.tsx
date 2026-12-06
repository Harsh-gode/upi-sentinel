"use client";

import { useState } from "react";
import { DemoStatus, fmtNum, postJSON } from "@/lib/api";
import { usePoll } from "@/lib/usePoll";

const RATES = [20, 60, 200];

/** Start / stop the built-in live traffic stream (held-out test days replayed into the API). */
export default function LiveControl() {
  const { data: status, error, refresh } = usePoll<DemoStatus>("/demo/status", 1000);
  const [rate, setRate] = useState(60);
  const [busy, setBusy] = useState(false);

  const act = async (path: string, body?: unknown) => {
    setBusy(true);
    try {
      await postJSON(path, body);
      refresh();
    } finally {
      setBusy(false);
    }
  };

  if (error) {
    return (
      <div className="live">
        <span className="dot err" />
        <span className="muted">API offline. Start it with <span className="mono">make serve</span></span>
      </div>
    );
  }

  const running = status?.running ?? false;
  const pct = status && status.total ? (status.sent / status.total) * 100 : 0;

  return (
    <div className="live">
      <span className={`dot ${running ? "on" : ""}`} />
      <div style={{ minWidth: 150 }}>
        <div style={{ fontWeight: 600, fontSize: 13 }}>{running ? `Live · ${status?.rate} txn/s` : "Live stream paused"}</div>
        <div className="faint" style={{ fontSize: 11.5 }}>
          {fmtNum(status?.sent)} / {fmtNum(status?.total)} test transactions
        </div>
      </div>
      <div className="progress" aria-label="stream progress">
        <span style={{ width: `${pct}%` }} />
      </div>
      {!running && (
        <select
          aria-label="stream speed"
          value={rate}
          onChange={(e) => setRate(Number(e.target.value))}
          style={{ background: "var(--bg)", border: "1px solid var(--border)", borderRadius: 8, padding: "7px 8px" }}
        >
          {RATES.map((r) => (
            <option key={r} value={r}>{r} txn/s</option>
          ))}
        </select>
      )}
      {running ? (
        <button className="btn btn-danger" disabled={busy} onClick={() => act("/demo/stop")}>Pause</button>
      ) : (
        <button className="btn btn-primary" disabled={busy || !status?.total} onClick={() => act("/demo/start", { rate })}>
          Start live stream
        </button>
      )}
    </div>
  );
}
