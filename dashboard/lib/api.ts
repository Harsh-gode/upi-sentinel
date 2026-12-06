export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export type Decision = "ALLOW" | "REVIEW" | "BLOCK";

export interface Reason {
  feature: string;
  reason: string;
  detail?: string;
  value: number;
  impact: number;
}

export interface ScoredTxn {
  txn_id: string | null;
  timestamp: string;
  payer_id: string;
  payee_id: string;
  payee_type: "user" | "merchant";
  amount: number;
  channel: string;
  device_id: string;
  city: string;
  merchant_category?: string;
  note?: string;
  score: number;
  decision: Decision;
  reasons: Reason[];
}

export interface Stats {
  scored: number;
  decisions: Partial<Record<Decision, number>>;
  amounts: Partial<Record<Decision, number>>;
  latency_ms: { p50: number | null; p95: number | null; p99: number | null };
  last_transaction_time: string | null;
}

export interface TimelinePoint {
  time: string;
  ALLOW: number;
  REVIEW: number;
  BLOCK: number;
}

export interface RingSummary {
  ring_id: string;
  members: string[];
  size: number;
  roles: Record<string, string>;
  victims: number;
  suspicious_amount: number;
  top_receiver: string | null;
  cycles: string[][];
  pattern: "mule_network" | "money_cycling";
  device_links: number;
  first_seen: string;
  last_seen: string;
}

export interface RingDetail extends RingSummary {
  graph: {
    nodes: { id: string; role: string; received: number }[];
    links: { source: string; target: string; kind: "money" | "device"; amount: number; count: number }[];
  };
}

export interface DemoStatus {
  running: boolean;
  rate: number;
  sent: number;
  total: number;
}

export interface ScoreResult {
  txn_id: string | null;
  fraud_probability: number;
  decision: Decision;
  reasons: Reason[];
  latency_ms: number;
}

export interface Account {
  account_id: string;
  payments_sent: number;
  devices: number;
  device_ids?: string[];
  cities: string[];
  distinct_payees: number;
  suspicious_role: string | null;
  ring_id: string | null;
  recent_flagged: number;
  recent_total: number;
  recent: ScoredTxn[];
}

export interface CaseReport {
  subject_type: "transaction" | "ring";
  subject_id: string;
  mode: string;
  report: string;
  steps: string[];
  sources: { id: string; title: string; section: string; score: number }[];
}

export interface AskResult {
  answer: string;
  tool_calls: { tool: string; args: Record<string, unknown>; result_preview?: string }[];
}

export interface CopilotStatus {
  llm: { provider: string; model: string; configured: boolean };
  chunks: number;
  embeddings: string;
  vector_store: string;
}

export async function getJSON<T>(path: string): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, { cache: "no-store" });
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
  return res.json() as Promise<T>;
}

export async function postJSON<T>(path: string, body?: unknown): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) {
    const detail = await res.text();
    throw new Error(`${res.status}: ${detail}`);
  }
  return res.json() as Promise<T>;
}

const inr = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 });
const num = new Intl.NumberFormat("en-IN");

export const fmtINR = (v: number | undefined | null) => inr.format(v ?? 0);
export const fmtNum = (v: number | undefined | null) => num.format(v ?? 0);
export const fmtPct = (v: number) => `${(v * 100).toFixed(1)}%`;
export const fmtTime = (iso: string) =>
  new Date(iso.replace(" ", "T")).toLocaleString("en-IN", {
    day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", hour12: false,
  });
