-- name: fraud_by_hour
-- description: Confirmed fraud and model alerts by hour of day (when do attacks happen?)
SELECT
    extract(hour FROM t.ts)::int                                     AS hour,
    count(*)                                                          AS payments,
    count(r.txn_id)                                                   AS confirmed_fraud,
    round(100.0 * count(r.txn_id) / count(*), 3)                      AS fraud_rate_pct,
    count(*) FILTER (WHERE t.decision IN ('REVIEW', 'BLOCK'))         AS alerts
FROM transactions t
LEFT JOIN fraud_reports r USING (txn_id)
GROUP BY 1
ORDER BY 1;
