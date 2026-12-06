-- name: channel_risk
-- description: Fraud rate and loss by UPI channel (QR, pay-to-UPI-ID, collect request)
SELECT
    t.channel,
    count(*)                                                    AS payments,
    count(r.txn_id)                                             AS confirmed_fraud,
    round(100.0 * count(r.txn_id) / count(*), 3)                AS fraud_rate_pct,
    round(coalesce(sum(t.amount) FILTER (WHERE r.txn_id IS NOT NULL), 0), 2) AS fraud_amount,
    round(avg(t.amount) FILTER (WHERE r.txn_id IS NOT NULL), 2) AS avg_fraud_amount
FROM transactions t
LEFT JOIN fraud_reports r USING (txn_id)
GROUP BY 1
ORDER BY fraud_rate_pct DESC;
