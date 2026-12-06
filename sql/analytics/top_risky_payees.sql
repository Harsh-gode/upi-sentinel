-- name: top_risky_payees
-- description: Accounts receiving the most flagged money in live traffic (likely mules / cash-outs)
WITH flagged AS (
    SELECT payee_id, amount, payer_id, ts
    FROM transactions
    WHERE source = 'live' AND decision IN ('REVIEW', 'BLOCK')
)
SELECT
    payee_id                      AS account_id,
    count(*)                      AS flagged_payments,
    count(DISTINCT payer_id)      AS distinct_payers,
    round(sum(amount), 2)         AS flagged_amount,
    min(ts)                       AS first_flagged,
    max(ts)                       AS last_flagged
FROM flagged
GROUP BY payee_id
ORDER BY flagged_amount DESC
LIMIT 25;
