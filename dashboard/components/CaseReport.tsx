"use client";

import { useState } from "react";
import Markdown from "react-markdown";
import { CaseReport as Report, postJSON } from "@/lib/api";

/** Button that asks the AI copilot (LangGraph + RAG) for a case report, then renders it. */
export default function CaseReport({ subjectType, subjectId }: { subjectType: "transaction" | "ring"; subjectId: string }) {
  const [report, setReport] = useState<Report | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const generate = async () => {
    setBusy(true);
    setError(null);
    try {
      setReport(await postJSON<Report>("/copilot/report", { subject_type: subjectType, subject_id: subjectId }));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const current = report && report.subject_id === subjectId ? report : null;

  return (
    <div className="case-report">
      {!current && (
        <button className="btn btn-ai" onClick={generate} disabled={busy}>
          {busy ? "Writing case report…" : "✦ Generate AI case report"}
        </button>
      )}
      {error && <p style={{ color: "var(--block)" }}>{error}</p>}
      {current && (
        <>
          <div className="report-meta">
            <span className={`mode ${current.mode === "llm" ? "mode-llm" : ""}`}>
              {current.mode === "llm" ? "LLM · verified" : current.mode}
            </span>
            <span className="faint">{current.steps.join(" → ")}</span>
          </div>
          <div className="markdown">
            <Markdown>{current.report}</Markdown>
          </div>
          <details className="sources">
            <summary>Playbook passages used ({current.sources.length})</summary>
            <ul>
              {current.sources.map((s) => (
                <li key={s.id}>
                  <span className="mono">{s.id}</span> · {s.title} - {s.section}{" "}
                  <span className="faint">(similarity {s.score.toFixed(2)})</span>
                </li>
              ))}
            </ul>
          </details>
          <button className="btn" style={{ marginTop: 10 }} onClick={generate} disabled={busy}>
            {busy ? "Regenerating…" : "Regenerate"}
          </button>
        </>
      )}
    </div>
  );
}
