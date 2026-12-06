"use client";

import { useState } from "react";
import PageHeader from "@/components/PageHeader";
import { Badge, ReasonBars } from "@/components/ui";
import { Account, fmtINR, fmtPct, getJSON, postJSON, ScoreResult, Stats } from "@/lib/api";
import { usePoll } from "@/lib/usePoll";

interface Form {
  payer_id: string;
  payee_id: string;
  payee_type: "user" | "merchant";
  amount: string;
  channel: "qr" | "intent" | "collect";
  device_id: string;
  city: string;
  timestamp: string;
  burst: string;
  note: string;
}

interface Sent extends ScoreResult {
  payee: string;
  amount: number;
}

const PRESETS: { label: string; hint: string; form: Omit<Form, "timestamp"> }[] = [
  {
    label: "Normal grocery payment",
    hint: "Small QR payment to a merchant",
    form: { payer_id: "U07001", payee_id: "M0010", payee_type: "merchant", amount: "320", channel: "qr", device_id: "D900001", city: "Pune", burst: "1", note: "" },
  },
  {
    label: "Account takeover burst",
    hint: "Unknown phone drains the account: 4 transfers to different strangers, 3 minutes apart",
    form: { payer_id: "U00150", payee_id: "X0201", payee_type: "user", amount: "18000", channel: "intent", device_id: "D_ATTACKER_9", city: "Kolkata", burst: "4", note: "" },
  },
  {
    label: "Collect-request scam",
    hint: "Victim approves a collect request from a new account, then 'retries'",
    form: { payer_id: "U00160", payee_id: "X0402", payee_type: "user", amount: "8999", channel: "collect", device_id: "", city: "Delhi", burst: "2", note: "kyc update charges urgent" },
  },
];

const CITIES = ["Mumbai", "Pune", "Delhi", "Bengaluru", "Hyderabad", "Chennai", "Kolkata", "Ahmedabad", "Jaipur", "Lucknow", "Nagpur", "Indore"];

/** X0201 -> X0202: next payee in a burst (collect scams repeat the same payee). */
const nextId = (id: string, step: number) =>
  id.replace(/(\d+)$/, (d) => String(Number(d) + step).padStart(d.length, "0"));

const toLocalInput = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}T${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;

export default function ScorePage() {
  const { data: stats } = usePoll<Stats>("/stats", 5000);
  const [form, setForm] = useState<Form>({ ...PRESETS[1].form, timestamp: "" });
  const [results, setResults] = useState<Sent[]>([]);
  const [picked, setPicked] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  /** Victim pays from their own phone and city: look those up for presets that leave device blank. */
  const pickPreset = async (preset: Omit<Form, "timestamp">) => {
    setResults([]);
    setForm((f) => ({ ...preset, timestamp: f.timestamp }));
    if (!preset.device_id) {
      try {
        const acc = await getJSON<Account>(`/accounts/${preset.payer_id}`);
        setForm((f) => ({ ...f, device_id: acc.device_ids?.[0] ?? "D000001", city: acc.cities?.[0] ?? f.city }));
      } catch {
        setForm((f) => ({ ...f, device_id: "D000001" }));
      }
    }
  };

  const set = (k: keyof Form) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    setForm((f) => ({ ...f, [k]: e.target.value }));

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const start = form.timestamp
      ? new Date(form.timestamp)
      : stats?.last_transaction_time
        ? new Date(new Date(stats.last_transaction_time.replace(" ", "T")).getTime() + 60_000)
        : new Date("2026-11-30T23:50:00");
    const n = Number(form.burst);
    const sent: Sent[] = [];
    try {
      for (let i = 0; i < n; i++) {
        const payee = form.channel === "collect" ? form.payee_id : nextId(form.payee_id, i);
        const amount = Math.round(Number(form.amount) * (form.channel === "collect" ? 1 : Math.pow(0.75, i)));
        const res = await postJSON<ScoreResult>("/transactions/score", {
          ...form,
          payee_id: payee,
          amount,
          timestamp: toLocalInput(new Date(start.getTime() + i * 3 * 60_000)),
        });
        sent.push({ ...res, payee, amount });
      }
      setResults(sent);
      setPicked(0);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const current = results[picked];
  const stopped = results.filter((r) => r.decision !== "ALLOW").length;

  return (
    <>
      <PageHeader title="Test a payment" subtitle="Send payments through the live model and see each decision and its reasons" />
      <div className="grid two-col">
        <section className="panel">
          <h2 className="panel-title">Payment</h2>
          <div className="presets">
            {PRESETS.map((p) => (
              <button key={p.label} type="button" className="btn" title={p.hint}
                onClick={() => pickPreset(p.form)}>
                {p.label}
              </button>
            ))}
          </div>
          <form className="form" onSubmit={submit}>
            <div className="field"><label htmlFor="payer">Payer account</label><input id="payer" value={form.payer_id} onChange={set("payer_id")} required /></div>
            <div className="field"><label htmlFor="payee">Payee account</label><input id="payee" value={form.payee_id} onChange={set("payee_id")} required /></div>
            <div className="field"><label htmlFor="amount">Amount (₹)</label><input id="amount" type="number" min="1" step="any" value={form.amount} onChange={set("amount")} required /></div>
            <div className="field">
              <label htmlFor="ptype">Payee type</label>
              <select id="ptype" value={form.payee_type} onChange={set("payee_type")}>
                <option value="user">Person (P2P)</option><option value="merchant">Merchant</option>
              </select>
            </div>
            <div className="field">
              <label htmlFor="channel">Channel</label>
              <select id="channel" value={form.channel} onChange={set("channel")}>
                <option value="qr">QR scan</option><option value="intent">Pay to UPI ID</option><option value="collect">Collect request</option>
              </select>
            </div>
            <div className="field">
              <label htmlFor="city">City</label>
              <select id="city" value={form.city} onChange={set("city")}>
                {CITIES.map((c) => <option key={c}>{c}</option>)}
              </select>
            </div>
            <div className="field"><label htmlFor="device">Device ID</label><input id="device" value={form.device_id} onChange={set("device_id")} required /></div>
            <div className="field">
              <label htmlFor="burst">Number of payments</label>
              <select id="burst" value={form.burst} onChange={set("burst")}>
                <option value="1">1 payment</option>
                <option value="2">2 payments, 3 min apart</option>
                <option value="3">3 payments, 3 min apart</option>
                <option value="4">4 payments, 3 min apart</option>
              </select>
            </div>
            <div className="field" style={{ gridColumn: "1 / -1" }}>
              <label htmlFor="note">Payment note <span className="faint">(read by the NLP scam-wording model)</span></label>
              <input id="note" value={form.note} onChange={set("note")} maxLength={200} placeholder="e.g. dinner split, or: refund processing fee" />
            </div>
            <div className="field" style={{ gridColumn: "1 / -1" }}>
              <label htmlFor="ts">Time <span className="faint">(blank = just after the latest live payment)</span></label>
              <input id="ts" type="datetime-local" value={form.timestamp} onChange={set("timestamp")} />
            </div>
            <div style={{ gridColumn: "1 / -1", marginTop: 6 }}>
              <button className="btn btn-primary" disabled={busy}>{busy ? "Scoring…" : "Score payment"}</button>
            </div>
          </form>
          {error && <p style={{ color: "var(--block)" }}>{error}</p>}
        </section>

        <section className="panel">
          <h2 className="panel-title">Decision</h2>
          {current ? (
            <>
              {results.length > 1 && (
                <>
                  <p style={{ marginTop: 0 }}>
                    <strong>{stopped} of {results.length}</strong> payments stopped or held. Click one to see why.
                  </p>
                  <table style={{ marginBottom: 18 }}>
                    <tbody>
                      {results.map((r, i) => (
                        <tr key={i} className={`clickable ${i === picked ? "selected" : ""}`} onClick={() => setPicked(i)}>
                          <td className="faint">#{i + 1}</td>
                          <td className="mono">{r.payee}</td>
                          <td className="num">{fmtINR(r.amount)}</td>
                          <td><Badge decision={r.decision} /></td>
                          <td className="num mono">{fmtPct(r.fraud_probability)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </>
              )}
              <div style={{ display: "flex", alignItems: "center", gap: 14 }}>
                <Badge decision={current.decision} />
                <span className="faint">payment #{picked + 1} · scored in {current.latency_ms} ms</span>
              </div>
              <div className="gauge" style={{ margin: "10px 0 2px" }}>{fmtPct(current.fraud_probability)}</div>
              <div className="muted" style={{ marginBottom: 20 }}>fraud probability</div>
              <div className="panel-title">Why</div>
              <ReasonBars reasons={current.reasons} />
            </>
          ) : (
            <div className="empty">Pick a scenario or fill in a payment, then press <strong>Score payment</strong>.</div>
          )}
          <p className="faint" style={{ fontSize: 12, marginTop: 20 }}>
            Thresholds are tuned on validation data (BLOCK needs ≥97% precision), so a payment can be blocked
            below 50% probability. Test payments are added to the account&apos;s history, like real ones.
          </p>
        </section>
      </div>
    </>
  );
}
