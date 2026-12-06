"use client";

import { useState } from "react";
import PageHeader from "@/components/PageHeader";
import { fmtNum } from "@/lib/api";
import { usePoll } from "@/lib/usePoll";

interface ReportInfo { name: string; description: string }
interface ReportResult { name: string; rows: Record<string, unknown>[] }

const fmt = (v: unknown) => {
  if (v === null || v === undefined) return "-";
  if (typeof v === "number") return Number.isInteger(v) ? fmtNum(v) : v.toLocaleString("en-IN", { maximumFractionDigits: 3 });
  const s = String(v);
  return /^\d{4}-\d\d-\d\dT/.test(s) ? s.replace("T", " ").replace(/\.000$/, "").replace(/ 00:00:00$/, "") : s;
};

export default function ReportsPage() {
  const { data: list } = usePoll<ReportInfo[]>("/analytics", 60000);
  const [picked, setPicked] = useState<string | null>(null);
  const name = picked ?? list?.[0]?.name ?? null;
  const { data, error } = usePoll<ReportResult>(name ? `/analytics/${name}` : null, 5000);
  const rows = data && data.name === name ? data.rows : [];
  const cols = rows.length ? Object.keys(rows[0]) : [];

  return (
    <>
      <PageHeader title="SQL reports" subtitle="Saved PostgreSQL queries over history and live payments, refreshed every few seconds" />
      <div className="grid rings-layout">
        <section className="panel" style={{ padding: 10 }}>
          <h2 className="panel-title" style={{ padding: "8px 8px 0" }}>Reports</h2>
          {(list ?? []).map((r) => (
            <div key={r.name} className={`ring-item ${r.name === name ? "active" : ""}`} onClick={() => setPicked(r.name)}>
              <div className="mono" style={{ fontWeight: 700 }}>{r.name}</div>
              <div className="ring-meta">{r.description}</div>
            </div>
          ))}
        </section>
        <section className="panel">
          <h2 className="panel-title">
            {name ?? "Report"}
            <span className="faint" style={{ textTransform: "none", letterSpacing: 0 }}>sql/analytics/{name}.sql</span>
          </h2>
          {error ? (
            <div className="notice">
              No database connected. Start PostgreSQL and run the API with
              <pre className="setup">export DATABASE_URL=postgresql+psycopg://postgres@localhost:5432/sentinel{"\n"}python -m sentinel.db init --load{"\n"}make serve</pre>
            </div>
          ) : rows.length ? (
            <div className="scroll" style={{ maxHeight: 640 }}>
              <table>
                <thead><tr>{cols.map((c) => <th key={c} className={typeof rows[0][c] === "number" ? "num" : ""}>{c.replaceAll("_", " ")}</th>)}</tr></thead>
                <tbody>
                  {rows.map((r, i) => (
                    <tr key={i}>{cols.map((c) => <td key={c} className={typeof r[c] === "number" ? "num" : ""}>{fmt(r[c])}</td>)}</tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="empty">No rows yet. Live reports fill in once the stream is running.</div>
          )}
        </section>
      </div>
    </>
  );
}
