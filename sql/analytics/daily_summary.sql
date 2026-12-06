-- name: daily_summary
-- description: Payments, alerts, money blocked and confirmed fraud per day
SELECT day, payments, round(amount, 2) AS amount, reviewed, blocked,
       round(amount_blocked, 2) AS amount_blocked, confirmed_fraud, round(fraud_amount, 2) AS fraud_amount
FROM v_daily_summary
ORDER BY day;
