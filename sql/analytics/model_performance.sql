-- name: model_performance
-- description: Live model decisions compared with fraud confirmed later (precision / recall by fraud type)
SELECT
    coalesce(r.fraud_type, 'genuine')                                   AS outcome,
    count(*)                                                            AS payments,
    count(*) FILTER (WHERE t.decision = 'BLOCK')                        AS blocked,
    count(*) FILTER (WHERE t.decision = 'REVIEW')                       AS reviewed,
    count(*) FILTER (WHERE t.decision = 'ALLOW')                        AS allowed,
    round(100.0 * count(*) FILTER (WHERE t.decision <> 'ALLOW') / count(*), 2) AS flagged_pct
FROM transactions t
LEFT JOIN fraud_reports r USING (txn_id)
WHERE t.source = 'live'
GROUP BY 1
ORDER BY payments DESC;
