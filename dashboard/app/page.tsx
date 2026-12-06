"use client";

import Link from "next/link";
import { useState } from "react";
import AlertDrawer from "@/components/AlertDrawer";
import DecisionChart from "@/components/DecisionChart";
import PageHeader from "@/components/PageHeader";
import { AccountLink, Badge, Kpi } from "@/components/ui";
import { fmtINR, fmtNum, fmtPct, fmtTime, RingSummary, ScoredTxn, Stats, TimelinePoint } from "@/lib/api";
import { usePoll } from "@/lib/usePoll";

export default function Overview() {
  const { data: stats } = usePoll<Stats>("/stats", 1500);
  const { data: timeline } = usePoll<TimelinePoint[]>("/timeline?bucket_minutes=60&buckets=72", 3000);
  const { data: alerts } = usePoll<ScoredTxn[]>("/alerts?limit=40", 1500);
  const { data: rings } = usePoll<{ count: number; rings: RingSummary[] }>("/rings?limit=4", 4000);
  const [selected, setSelected] = useState<ScoredTxn | null>(null);

  const d = stats?.decisions ?? {};
  const flagged = (d.REVIEW ?? 0) + (d.BLOCK ?? 0);
  const flagRate = stats?.scored ? flagged / stats.scored : 0;

  return (
    <>
      <PageHeader title="Overview" subtitle="Every UPI payment scored in real time: allowed, sent for review or blocked" />

      <div className="grid kpis" style={{ marginBottom: 16 }}>
        <Kpi label="Payments scored" value={fmtNum(stats?.scored)}
          note={stats?.last_transaction_time ? `up to ${fmtTime(stats.last_transaction_time)}` : "waiting for traffic"} />
        <Kpi label="Flagged for review / blocked" value={fmtNum(flagged)} color="var(--review)"
          note={`${fmtPct(flagRate)} of traffic · ${fmtNum(d.BLOCK)} blocked`} />
        <Kpi label="Money stopped (BLOCK)" value={fmtINR(stats?.amounts?.BLOCK)} color="var(--block)"
          note={`${fmtINR(stats?.amounts?.REVIEW)} held for review`} />
        <Kpi label="Scoring latency (p95)" value={stats?.latency_ms.p95 != null ? `${stats.latency_ms.p95} ms` : "-"}
          note={stats?.latency_ms.p50 != null ? `p50 ${stats.latency_ms.p50} ms · p99 ${stats.latency_ms.p99} ms` : "per payment, server side"} />
      </div>

      <div className="grid two-col" style={{ marginBottom: 16 }}>
        <section className="panel">
          <h2 className="panel-title">Flagged payments per hour</h2>
          <DecisionChart data={timeline ?? []} />
        </section>
        <section className="panel">
          <h2 className="panel-title">
            Active fraud rings
            <Link href="/rings" style={{ color: "var(--accent)", textTransform: "none", letterSpacing: 0 }}>View all →</Link>
          </h2>
          <div style={{ fontSize: 34, fontWeight: 800 }}>{rings?.count ?? 0}</div>
          <div className="muted" style={{ marginBottom: 12 }}>networks of mule accounts detected in live traffic</div>
          {(rings?.rings ?? []).map((r) => (
            <Link key={r.ring_id} href={`/rings?id=${r.ring_id}`} className="ring-item" style={{ display: "block" }}>
              <div className="ring-head">
                <span className="mono" style={{ fontWeight: 700 }}>{r.ring_id}</span>
                <span style={{ fontWeight: 700 }}>{fmtINR(r.suspicious_amount)}</span>
              </div>
              <div className="ring-meta">
                {r.pattern === "money_cycling" ? "Money cycling loop" : "Mule network"} · {r.size} accounts · {r.victims} victims
              </div>
            </Link>
          ))}
          {!rings?.count && <div className="empty" style={{ padding: 20 }}>No rings yet</div>}
        </section>
      </div>

      <section className="panel">
        <h2 className="panel-title">Live alerts <span className="faint" style={{ textTransform: "none", letterSpacing: 0 }}>click a row for the reasons</span></h2>
        {alerts && alerts.length ? (
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th>Time</th><th>Decision</th><th>Payer</th><th>Payee</th><th>Channel</th>
                  <th className="num">Amount</th><th className="num">Risk</th><th>Top reason</th>
                </tr>
              </thead>
              <tbody>
                {alerts.map((a, i) => (
                  <tr key={`${a.txn_id}-${i}`} className="clickable" onClick={() => setSelected(a)}>
                    <td className="muted">{fmtTime(a.timestamp)}</td>
                    <td><Badge decision={a.decision} /></td>
                    <td><AccountLink id={a.payer_id} /></td>
                    <td><AccountLink id={a.payee_id} /></td>
                    <td className="muted">{a.channel}</td>
                    <td className="num">{fmtINR(a.amount)}</td>
                    <td className="num mono">{fmtPct(a.score)}</td>
                    <td className="muted">{a.reasons[0]?.reason ?? "-"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="empty">No alerts yet. Press <strong>Start live stream</strong> at the top right.</div>
        )}
      </section>

      <AlertDrawer txn={selected} onClose={() => setSelected(null)} />
    </>
  );
}
