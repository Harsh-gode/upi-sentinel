import Link from "next/link";
import { Decision, Reason } from "@/lib/api";

export function Badge({ decision }: { decision: Decision }) {
  return <span className={`badge badge-${decision}`}>{decision}</span>;
}

export function Role({ role }: { role: string | null | undefined }) {
  if (!role) return <span className="faint">-</span>;
  return <span className={`role role-${role}`}>{role}</span>;
}

export function AccountLink({ id }: { id: string }) {
  return (
    <Link href={`/accounts?id=${encodeURIComponent(id)}`} className="mono" style={{ color: "var(--accent)" }}>
      {id}
    </Link>
  );
}

/** Horizontal bars showing which signals pushed a payment towards fraud (SHAP impact). */
export function ReasonBars({ reasons }: { reasons: Reason[] }) {
  if (!reasons.length) return <p className="muted">No risk signals - payment looks normal.</p>;
  const max = Math.max(...reasons.map((r) => r.impact));
  return (
    <div>
      {reasons.map((r) => (
        <div className="reason" key={r.feature}>
          <div className="reason-top">
            <span>
              {r.reason}
              {r.detail && <span className="faint"> · {r.detail}</span>}
            </span>
            <span className="mono faint">+{r.impact.toFixed(2)}</span>
          </div>
          <div className="bar">
            <span style={{ width: `${Math.max(6, (r.impact / max) * 100)}%` }} />
          </div>
        </div>
      ))}
    </div>
  );
}

export function Kpi({ label, value, note, color }: { label: string; value: string; note?: string; color?: string }) {
  return (
    <div className="panel">
      <div className="kpi-label">{label}</div>
      <div className="kpi-value" style={color ? { color } : undefined}>{value}</div>
      {note && <div className="kpi-note">{note}</div>}
    </div>
  );
}
