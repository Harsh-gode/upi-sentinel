"use client";

import { fmtINR, fmtPct, fmtTime, ScoredTxn } from "@/lib/api";
import CaseReport from "./CaseReport";
import { AccountLink, Badge, ReasonBars } from "./ui";

export default function AlertDrawer({ txn, onClose }: { txn: ScoredTxn | null; onClose: () => void }) {
  if (!txn) return null;
  return (
    <>
      <div className="drawer-backdrop" onClick={onClose} />
      <aside className="drawer" role="dialog" aria-label="Alert details" style={{ width: 520 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <Badge decision={txn.decision} />
          <button className="btn" onClick={onClose}>Close</button>
        </div>
        <h2 style={{ margin: "16px 0 2px", fontSize: 26 }}>{fmtINR(txn.amount)}</h2>
        <div className="muted">
          Fraud probability <strong style={{ color: "var(--text)" }}>{fmtPct(txn.score)}</strong>
        </div>

        <dl className="kv">
          <dt>Transaction</dt><dd className="mono">{txn.txn_id ?? "manual"}</dd>
          <dt>Time</dt><dd>{fmtTime(txn.timestamp)}</dd>
          <dt>Payer</dt><dd><AccountLink id={txn.payer_id} /></dd>
          <dt>Payee</dt><dd><AccountLink id={txn.payee_id} /> <span className="faint">({txn.payee_type})</span></dd>
          <dt>Channel</dt><dd>{txn.channel}</dd>
          <dt>Device</dt><dd className="mono">{txn.device_id}</dd>
          <dt>City</dt><dd>{txn.city}</dd>
          {txn.note && (<><dt>Note</dt><dd>&ldquo;{txn.note}&rdquo;</dd></>)}
        </dl>

        <div className="panel-title">Why it was flagged</div>
        <ReasonBars reasons={txn.reasons} />
        <p className="faint" style={{ fontSize: 12, marginTop: 18 }}>
          Bars show each signal&apos;s SHAP contribution towards fraud for this specific payment.
        </p>
        {txn.txn_id && <CaseReport subjectType="transaction" subjectId={txn.txn_id} />}
      </aside>
    </>
  );
}
