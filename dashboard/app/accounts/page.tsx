"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import PageHeader from "@/components/PageHeader";
import { AccountLink, Badge, Kpi, Role } from "@/components/ui";
import { Account, fmtINR, fmtPct, fmtTime } from "@/lib/api";
import { usePoll } from "@/lib/usePoll";

function AccountView() {
  const params = useSearchParams();
  const router = useRouter();
  const id = params.get("id");
  const [query, setQuery] = useState(id ?? "");
  const { data: acc, error } = usePoll<Account>(id ? `/accounts/${encodeURIComponent(id)}` : null, 3000);

  return (
    <>
      <PageHeader title="Account lookup" subtitle="Behaviour, suspected role and recent payments for any account" />
      <form className="panel" style={{ display: "flex", gap: 10, marginBottom: 16 }}
        onSubmit={(e) => { e.preventDefault(); if (query.trim()) router.push(`/accounts?id=${encodeURIComponent(query.trim())}`); }}>
        <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Account ID, e.g. U00042, X0101, C03"
          style={{ flex: 1, background: "var(--bg)", border: "1px solid var(--border)", borderRadius: 8, padding: "9px 12px" }} />
        <button className="btn btn-primary">Look up</button>
      </form>

      {!id && <div className="panel empty">Enter an account ID, or click any account in the alerts or rings.</div>}
      {id && error && <div className="panel empty">No account <span className="mono">{id}</span> in the system yet.</div>}
      {acc && acc.account_id === id && (
        <>
          <div className="grid kpis" style={{ marginBottom: 16 }}>
            <Kpi label="Suspected role" value={acc.suspicious_role ?? "none"}
              color={acc.suspicious_role && acc.suspicious_role !== "unconfirmed" ? "var(--block)" : undefined}
              note={acc.ring_id ? `member of ring ${acc.ring_id}` : "not part of a detected ring"} />
            <Kpi label="Payments sent" value={String(acc.payments_sent)} note={`${acc.distinct_payees} different payees`} />
            <Kpi label="Devices used" value={String(acc.devices)} note={acc.cities.join(", ") || "-"} />
            <Kpi label="Flagged recently" value={`${acc.recent_flagged} / ${acc.recent_total}`} note="live payments involving this account" />
          </div>
          {acc.ring_id && (
            <div className="notice">
              This account is part of fraud ring <strong>{acc.ring_id}</strong> as a <Role role={acc.suspicious_role} />.{" "}
              <Link href={`/rings?id=${acc.ring_id}`} style={{ textDecoration: "underline" }}>Open the ring graph →</Link>
            </div>
          )}
          <section className="panel">
            <h2 className="panel-title">Recent live payments</h2>
            {acc.recent.length ? (
              <table>
                <thead><tr><th>Time</th><th>Decision</th><th>From</th><th>To</th><th className="num">Amount</th><th className="num">Risk</th></tr></thead>
                <tbody>
                  {acc.recent.map((t, i) => (
                    <tr key={`${t.txn_id}-${i}`}>
                      <td className="muted">{fmtTime(t.timestamp)}</td>
                      <td><Badge decision={t.decision} /></td>
                      <td><AccountLink id={t.payer_id} /></td>
                      <td><AccountLink id={t.payee_id} /></td>
                      <td className="num">{fmtINR(t.amount)}</td>
                      <td className="num mono">{fmtPct(t.score)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <div className="empty">No live payments for this account yet.</div>
            )}
          </section>
        </>
      )}
    </>
  );
}

export default function AccountsPage() {
  return (
    <Suspense fallback={<div className="empty">Loading…</div>}>
      <AccountView />
    </Suspense>
  );
}
