# Power BI dashboard

`python -m sentinel.reports` writes a star-schema dataset to `reports/powerbi/`:

| Table | Grain | Key columns |
|---|---|---|
| `fact_payments` | one row per payment (~357k) | `txn_id`, `date_key`, `hour`, `payer_id`, `payee_id`, `channel`, `amount`, `is_fraud`, `fraud_type`, `fraud_score`, `decision` |
| `dim_date` | one row per day | `date_key`, `date`, `day_name`, `week`, `is_weekend` |
| `dim_account` | one row per account | `account_id`, `account_kind`, `home_city`, `created_at` |
| `dim_channel` | one row per UPI channel | `channel`, `channel_name`, `initiated_by` |

`fraud_score` and `decision` are filled for the 9-day test period the model never trained on. Earlier rows show
`NOT SCORED (training period)`.

## 1. Load the data

- **Power BI Desktop** (Windows): *Get data → Text/CSV*, load all four files.
- **On a Mac:** Power BI Desktop is Windows-only. Use a college lab PC or a Windows VM, or use the Power BI web
  service (app.powerbi.com, sign in with your college account). There, upload the files and build the report in
  the browser.
- **Direct from PostgreSQL** (optional): *Get data → PostgreSQL database* and pick the `v_daily_summary` and
  `v_alerts` views from `sql/schema.sql` to see live API data.

## 2. Relationships (Model view)

| From | To | Cardinality | Active |
|---|---|---|---|
| `fact_payments[date_key]` | `dim_date[date_key]` | many-to-one | yes |
| `fact_payments[channel]` | `dim_channel[channel]` | many-to-one | yes |
| `fact_payments[payer_id]` | `dim_account[account_id]` | many-to-one | yes |
| `fact_payments[payee_id]` | `dim_account[account_id]` | many-to-one | no (use `USERELATIONSHIP`) |

## 3. DAX measures

```dax
Payments = COUNTROWS ( fact_payments )

Payment Value = SUM ( fact_payments[amount] )

Fraud Payments = CALCULATE ( [Payments], fact_payments[is_fraud] = 1 )

Fraud Value = CALCULATE ( [Payment Value], fact_payments[is_fraud] = 1 )

Fraud Rate = DIVIDE ( [Fraud Payments], [Payments] )

Flagged = CALCULATE ( [Payments], fact_payments[decision] IN { "REVIEW", "BLOCK" } )

Alert Precision =
DIVIDE (
    CALCULATE ( [Payments], fact_payments[decision] IN { "REVIEW", "BLOCK" }, fact_payments[is_fraud] = 1 ),
    [Flagged]
)

Fraud Caught % =
DIVIDE (
    CALCULATE ( [Fraud Payments], fact_payments[decision] IN { "REVIEW", "BLOCK" } ),
    CALCULATE ( [Fraud Payments], fact_payments[decision] <> "NOT SCORED (training period)" )
)

Fraud Received by Payee =
CALCULATE ( [Fraud Value], USERELATIONSHIP ( fact_payments[payee_id], dim_account[account_id] ) )
```

## 4. Suggested report page: "Fraud overview"

1. **KPI cards:** Payments, Fraud Rate, Fraud Value, Fraud Caught %, Alert Precision
2. **Line chart:** `dim_date[date]` × Fraud Payments (shows fraud growing over the month)
3. **Clustered bar:** `fraud_type` × Fraud Value
4. **Column chart:** `hour` × Fraud Rate (fraud peaks at night)
5. **Matrix:** `dim_channel[channel_name]` rows, Payments / Fraud Rate / Fraud Value columns
6. **Table:** top 10 `dim_account[account_id]` by Fraud Received by Payee (likely mule accounts)
7. **Slicers:** `dim_date[week]`, `dim_channel[channel_name]`, `decision`

Save a screenshot of the finished page to `docs/screenshots/powerbi.png` and link it from the README.
