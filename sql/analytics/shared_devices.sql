-- name: shared_devices
-- description: Phones used by several accounts that sent flagged payments (window function ranking)
WITH device_use AS (
    SELECT device_id,
           count(DISTINCT payer_id)                                   AS accounts,
           count(*) FILTER (WHERE decision IN ('REVIEW', 'BLOCK'))     AS flagged_payments,
           round(sum(amount) FILTER (WHERE decision IN ('REVIEW', 'BLOCK')), 2) AS flagged_amount
    FROM transactions
    WHERE source = 'live'
    GROUP BY device_id
)
SELECT device_id, accounts, flagged_payments, flagged_amount,
       rank() OVER (ORDER BY flagged_amount DESC NULLS LAST) AS risk_rank
FROM device_use
WHERE accounts > 1 AND flagged_payments > 0
ORDER BY risk_rank
LIMIT 25;
