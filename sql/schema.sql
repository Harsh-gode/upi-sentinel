-- UPI Sentinel database schema (PostgreSQL 16, optional pgvector)
-- Applied automatically by `python -m sentinel.db init`.

CREATE TABLE IF NOT EXISTS accounts (
    account_id   TEXT PRIMARY KEY,
    account_kind TEXT NOT NULL CHECK (account_kind IN ('user', 'merchant')),
    home_city    TEXT,
    created_at   TIMESTAMP
);

-- Every payment: historical ones (loaded) and live ones (scored by the API)
CREATE TABLE IF NOT EXISTS transactions (
    txn_id            TEXT PRIMARY KEY,
    ts                TIMESTAMP NOT NULL,
    payer_id          TEXT NOT NULL,
    payee_id          TEXT NOT NULL,
    payee_type        TEXT NOT NULL,
    amount            NUMERIC(12, 2) NOT NULL CHECK (amount > 0),
    channel           TEXT NOT NULL,
    device_id         TEXT NOT NULL,
    city              TEXT,
    merchant_category TEXT,
    note              TEXT,
    source            TEXT NOT NULL DEFAULT 'live' CHECK (source IN ('history', 'live')),
    score             REAL,
    decision          TEXT CHECK (decision IN ('ALLOW', 'REVIEW', 'BLOCK')),
    reasons           JSONB,
    scored_at         TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_txn_ts ON transactions (ts);
CREATE INDEX IF NOT EXISTS ix_txn_payer ON transactions (payer_id, ts);
CREATE INDEX IF NOT EXISTS ix_txn_payee ON transactions (payee_id, ts);
CREATE INDEX IF NOT EXISTS ix_txn_flagged ON transactions (ts) WHERE decision IN ('REVIEW', 'BLOCK');

-- Confirmed fraud, as reported later by customers / investigations (ground truth)
CREATE TABLE IF NOT EXISTS fraud_reports (
    txn_id      TEXT PRIMARY KEY,  -- reports arrive from a separate system, so no FK
    fraud_type  TEXT NOT NULL,
    reported_at TIMESTAMP NOT NULL
);

-- Latest snapshot of detected fraud rings
CREATE TABLE IF NOT EXISTS rings (
    ring_id           TEXT PRIMARY KEY,
    pattern           TEXT NOT NULL,
    size              INT NOT NULL,
    victims           INT NOT NULL,
    suspicious_amount NUMERIC(14, 2) NOT NULL,
    first_seen        TIMESTAMP,
    last_seen         TIMESTAMP,
    detected_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS ring_members (
    ring_id    TEXT REFERENCES rings (ring_id) ON DELETE CASCADE,
    account_id TEXT NOT NULL,
    role       TEXT NOT NULL,
    PRIMARY KEY (ring_id, account_id)
);

-- AI copilot output, kept for audit
CREATE TABLE IF NOT EXISTS case_reports (
    id           BIGSERIAL PRIMARY KEY,
    subject_type TEXT NOT NULL,
    subject_id   TEXT NOT NULL,
    mode         TEXT NOT NULL,
    report       TEXT NOT NULL,
    sources      JSONB,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------- reporting views
-- Used by the analytics API, the Excel report and Power BI.
CREATE OR REPLACE VIEW v_daily_summary AS
SELECT
    date_trunc('day', t.ts)::date                                   AS day,
    count(*)                                                        AS payments,
    sum(t.amount)                                                   AS amount,
    count(*) FILTER (WHERE t.decision = 'REVIEW')                   AS reviewed,
    count(*) FILTER (WHERE t.decision = 'BLOCK')                    AS blocked,
    coalesce(sum(t.amount) FILTER (WHERE t.decision = 'BLOCK'), 0)  AS amount_blocked,
    count(r.txn_id)                                                 AS confirmed_fraud,
    coalesce(sum(t.amount) FILTER (WHERE r.txn_id IS NOT NULL), 0)  AS fraud_amount
FROM transactions t
LEFT JOIN fraud_reports r USING (txn_id)
GROUP BY 1;

CREATE OR REPLACE VIEW v_alerts AS
SELECT t.txn_id, t.ts, t.payer_id, t.payee_id, t.amount, t.channel, t.city, t.note,
       t.score, t.decision, t.reasons -> 0 ->> 'reason' AS top_reason,
       r.fraud_type AS confirmed_fraud_type
FROM transactions t
LEFT JOIN fraud_reports r USING (txn_id)
WHERE t.decision IN ('REVIEW', 'BLOCK');
