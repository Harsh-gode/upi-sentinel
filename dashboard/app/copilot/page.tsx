"use client";

import { useState } from "react";
import Markdown from "react-markdown";
import PageHeader from "@/components/PageHeader";
import { AskResult, CopilotStatus, postJSON } from "@/lib/api";
import { usePoll } from "@/lib/usePoll";

const SUGGESTIONS = [
  "What are the 3 most recent blocked payments and why were they blocked?",
  "Which fraud ring has the most victims? Who is its cash-out account?",
  "Which UPI channel has the highest fraud rate? Use the SQL report.",
  "An alert is a collect request with a 'KYC update' note. What should I do?",
];

interface Turn {
  question: string;
  result?: AskResult;
  error?: string;
}

export default function CopilotPage() {
  const { data: status } = usePoll<CopilotStatus>("/copilot/status", 10000);
  const [question, setQuestion] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [busy, setBusy] = useState(false);

  const send = async (q: string) => {
    if (!q.trim() || busy) return;
    setBusy(true);
    setQuestion("");
    setTurns((t) => [...t, { question: q }]);
    try {
      const result = await postJSON<AskResult>("/copilot/ask", { question: q });
      setTurns((t) => t.map((x, i) => (i === t.length - 1 ? { ...x, result } : x)));
    } catch (e) {
      const error = e instanceof Error ? e.message : String(e);
      setTurns((t) => t.map((x, i) => (i === t.length - 1 ? { ...x, error } : x)));
    } finally {
      setBusy(false);
    }
  };

  const llmReady = status?.llm.configured;

  return (
    <>
      <PageHeader title="AI copilot" subtitle="Ask about live alerts, accounts, rings and SQL reports. The agent picks the tools, then answers" />
      <div className="grid two-col">
        <section className="panel">
          <h2 className="panel-title">Ask the copilot</h2>
          {status && !llmReady && (
            <div className="notice">
              The chat agent needs an LLM. Get a free key at console.groq.com, then restart the API with:
              <pre className="setup">export GROQ_API_KEY=gsk_...{"\n"}make serve</pre>
              AI case reports still work without a key (template mode).
            </div>
          )}
          <div className="chat">
            {turns.map((t, i) => (
              <div key={i} className="chat">
                <div className="msg msg-user">{t.question}</div>
                <div className="msg msg-ai">
                  {t.result ? (
                    <>
                      <div className="markdown"><Markdown>{t.result.answer}</Markdown></div>
                      {t.result.tool_calls.length > 0 && (
                        <div className="tool-trace">
                          Tools used:
                          {t.result.tool_calls.map((c, j) => (
                            <span key={j} className="tool-chip" title={c.result_preview}>
                              {c.tool}({Object.values(c.args).map(String).join(", ")})
                            </span>
                          ))}
                        </div>
                      )}
                    </>
                  ) : t.error ? (
                    <span style={{ color: "var(--block)" }}>{t.error}</span>
                  ) : (
                    <span className="muted">Thinking: calling tools…</span>
                  )}
                </div>
              </div>
            ))}
          </div>
          <form style={{ marginTop: turns.length ? 18 : 0 }} onSubmit={(e) => { e.preventDefault(); send(question); }}>
            <textarea rows={3} value={question} onChange={(e) => setQuestion(e.target.value)}
              placeholder="e.g. Which ring should we act on first, and what are the steps?"
              onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(question); } }} />
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginTop: 10, gap: 10 }}>
              <div className="suggest">
                {turns.length === 0 && SUGGESTIONS.map((s) => (
                  <button type="button" key={s} className="btn" onClick={() => send(s)} disabled={busy}>{s}</button>
                ))}
              </div>
              <button className="btn btn-primary" disabled={busy || !question.trim()}>{busy ? "Working…" : "Ask"}</button>
            </div>
          </form>
        </section>

        <section className="panel">
          <h2 className="panel-title">How it works</h2>
          <dl className="status-grid">
            <dt>LLM</dt><dd>{status ? `${status.llm.model} (${status.llm.provider})${llmReady ? "" : " - not configured"}` : "-"}</dd>
            <dt>Agent</dt><dd>LangGraph tool-calling loop</dd>
            <dt>RAG store</dt><dd>{status ? `${status.vector_store} · ${status.chunks} playbook passages` : "-"}</dd>
            <dt>Embeddings</dt><dd>{status?.embeddings ?? "-"}</dd>
          </dl>
          <p className="muted" style={{ marginTop: 16 }}>Tools the agent can call:</p>
          <ul className="muted" style={{ paddingLeft: 18, lineHeight: 1.8 }}>
            <li><span className="mono">get_recent_alerts</span>, <span className="mono">get_transaction</span></li>
            <li><span className="mono">get_account</span>, <span className="mono">list_fraud_rings</span>, <span className="mono">get_fraud_ring</span></li>
            <li><span className="mono">run_sql_report</span> (PostgreSQL), <span className="mono">get_live_stats</span></li>
            <li><span className="mono">search_playbooks</span> (RAG over investigation playbooks)</li>
          </ul>
          <p className="faint" style={{ fontSize: 12, marginTop: 16 }}>
            The same tools are available to any MCP client (e.g. Claude Desktop) through
            <span className="mono"> python -m sentinel.copilot.mcp_server</span>.
          </p>
        </section>
      </div>
    </>
  );
}
