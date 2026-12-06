"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import PageHeader from "@/components/PageHeader";
import CaseReport from "@/components/CaseReport";
import RingGraph from "@/components/RingGraph";
import { AccountLink, Role } from "@/components/ui";
import { fmtINR, fmtTime, RingDetail, RingSummary } from "@/lib/api";
import { usePoll } from "@/lib/usePoll";

function RingsView() {
  const params = useSearchParams();
  const { data } = usePoll<{ count: number; rings: RingSummary[] }>("/rings?limit=100", 4000);
  const [picked, setPicked] = useState<string | null>(params.get("id"));
  const rings = data?.rings ?? [];
  const selectedId = picked && rings.some((r) => r.ring_id === picked) ? picked : rings[0]?.ring_id ?? null;
  const { data: ring } = usePoll<RingDetail>(selectedId ? `/rings/${selectedId}` : null, 8000);
  const shown = ring && ring.ring_id === selectedId ? ring : null;

  return (
    <>
      <PageHeader title="Fraud rings" subtitle="Groups of accounts linked by suspicious money flows or a shared phone" />
      {!rings.length ? (
        <div className="panel empty">No rings detected yet. Start the live stream and give it a minute.</div>
      ) : (
        <div className="grid rings-layout">
          <section className="panel" style={{ padding: 10 }}>
            <h2 className="panel-title" style={{ padding: "8px 8px 0" }}>{data?.count} rings detected</h2>
            <div className="scroll" style={{ maxHeight: 720 }}>
              {rings.map((r) => (
                <div key={r.ring_id} className={`ring-item ${r.ring_id === selectedId ? "active" : ""}`} onClick={() => setPicked(r.ring_id)}>
                  <div className="ring-head">
                    <span className="mono" style={{ fontWeight: 700 }}>{r.ring_id}</span>
                    <span style={{ fontWeight: 700 }}>{fmtINR(r.suspicious_amount)}</span>
                  </div>
                  <div className="ring-meta">
                    {r.pattern === "money_cycling" ? "Money cycling loop" : "Mule network"} · {r.size} accounts · {r.victims} victims
                  </div>
                </div>
              ))}
            </div>
          </section>

          <section className="panel">
            {shown ? (
              <>
                <h2 className="panel-title">
                  Ring {shown.ring_id} · {shown.pattern === "money_cycling" ? "money cycling loop" : "mule network"}
                  <span className="faint" style={{ textTransform: "none", letterSpacing: 0 }}>
                    {fmtTime(shown.first_seen)} → {fmtTime(shown.last_seen)}
                  </span>
                </h2>
                <div className="stat-row">
                  <div><div className="v">{fmtINR(shown.suspicious_amount)}</div><div className="l">suspicious money in</div></div>
                  <div><div className="v">{shown.size}</div><div className="l">ring accounts</div></div>
                  <div><div className="v">{shown.victims}</div><div className="l">victims paid in</div></div>
                  <div><div className="v">{shown.device_links}</div><div className="l">shared-phone links</div></div>
                </div>
                <RingGraph ring={shown} />
                <div className="legend" style={{ margin: "12px 0 18px" }}>
                  <span><i style={{ background: "#38bdf8" }} />Victim</span>
                  <span><i style={{ background: "#f43f5e" }} />Mule (receives &amp; forwards)</span>
                  <span><i style={{ background: "#a78bfa" }} />Cash-out (final destination)</span>
                  <span>→ money flow (thicker = more ₹)</span>
                  <span style={{ color: "#a78bfa" }}>- - shared phone</span>
                </div>
                {shown.pattern === "money_cycling" && shown.cycles.length > 0 && (
                  <p className="muted">
                    Money loops found: {shown.cycles.slice(0, 3).map((c) => [...c, c[0]].join(" → ")).join(" · ")}
                  </p>
                )}
                <CaseReport subjectType="ring" subjectId={shown.ring_id} />
                <table style={{ marginTop: 18 }}>
                  <thead><tr><th>Account</th><th>Role</th><th className="num">Received</th></tr></thead>
                  <tbody>
                    {shown.graph.nodes.filter((n) => n.role !== "victim").sort((a, b) => b.received - a.received).map((n) => (
                      <tr key={n.id}>
                        <td><AccountLink id={n.id} /></td>
                        <td><Role role={n.role} /></td>
                        <td className="num">{fmtINR(n.received)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </>
            ) : (
              <div className="empty">Loading ring…</div>
            )}
          </section>
        </div>
      )}
    </>
  );
}

export default function RingsPage() {
  return (
    <Suspense fallback={<div className="empty">Loading…</div>}>
      <RingsView />
    </Suspense>
  );
}
