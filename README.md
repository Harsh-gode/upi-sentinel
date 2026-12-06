# UPI Sentinel: Real-Time UPI Fraud Detection with Graph Intelligence and an AI Investigator Copilot

UPI Sentinel scores every UPI payment in about a millisecond, decides whether to **ALLOW**, **REVIEW** or **BLOCK** it and explains *why*. It also finds the **fraud rings** behind individual payments (mule accounts, cash-out points, money loops), stores everything in **PostgreSQL**, and gives investigators an **AI copilot** (LangGraph + RAG + MCP) that writes grounded case reports and answers questions about live data.

![Overview dashboard](docs/screenshots/overview.png)

## Skills map

| Area | What's in the project | Where |
|---|---|---|
| **Python, Pandas, NumPy** | simulator, online feature store, pipelines | `sentinel/` |
| **EDA** | executed notebook: imbalance, amounts, time, devices, mules, note text | `notebooks/01_eda.ipynb` |
| **ML: classification, model evaluation** | XGBoost vs logistic-regression baseline, time-based split, PR-AUC, tuned thresholds, SHAP | `sentinel/model.py` |
| **Regression** | Ridge forecast of hourly workload vs naive baselines | `sentinel/forecast.py` |
| **NLP** | scam-wording classifier for payment notes (TF-IDF words + char n-grams + LR) | `sentinel/nlp.py` |
| **Graph analytics** | NetworkX ring detection: roles, shared phones, money loops | `sentinel/graph.py` |
| **FastAPI, REST APIs** | scoring, alerts, rings, accounts, analytics, copilot, live demo stream | `sentinel/api.py` |
| **SQL, PostgreSQL** | schema, COPY bulk load, batched writer, CTEs, window functions, reporting views | `sql/`, `sentinel/db.py` |
| **pgvector, RAG** | playbook chunks embedded and searched by cosine distance | `sentinel/copilot/knowledge.py` |
| **LLM APIs, prompt engineering** | Groq via LangChain, grounded prompts with citations | `sentinel/copilot/prompts.py`, `llm.py` |
| **LangGraph, AI agents** | case-report workflow with a verification guardrail; tool-calling agent | `sentinel/copilot/report.py`, `agent.py` |
| **MCP** | MCP server exposing the fraud tools to any MCP client (e.g. Claude Desktop) | `sentinel/copilot/mcp_server.py` |
| **React, Next.js, TypeScript, HTML, CSS** | investigator dashboard, ring graph (d3-force), charts (Recharts) | `dashboard/` |
| **Streamlit** | Model Lab: threshold simulator, model evaluation, NLP tester, forecast | `lab/app.py` |
| **Excel, Power BI** | formula-driven Excel report with charts; star-schema dataset + DAX guide | `sentinel/reports.py`, `docs/powerbi.md` |
| **Docker, Azure, CI/CD** | Dockerfiles, compose stack, Azure Container Apps deploy script and workflow, GitHub Actions | `Dockerfile`, `deploy/azure/`, `.github/workflows/` |

## Architecture

```mermaid
flowchart LR
    SIM["Transaction simulator<br/>8,000 users · 4 fraud patterns<br/>payment notes"] -->|history| PG
    SIM -->|live replay| API
    subgraph Service["FastAPI service"]
        API["POST /transactions/score"] --> FS["Online feature store<br/>29 features"]
        NLP["NLP note model"] --> FS
        FS --> XGB["XGBoost"] --> DEC{"ALLOW / REVIEW / BLOCK<br/>+ SHAP reasons"}
        DEC --> LOG[("scored log")] --> GRAPH["Graph engine<br/>rings · roles · loops"]
        subgraph Copilot["AI copilot"]
            RAG["RAG: playbooks<br/>pgvector"] --> RG["LangGraph case report<br/>facts → retrieve → draft → verify"]
            AG["LangGraph tool-calling agent"]
        end
        GRAPH --> RG
        LOG --> AG
    end
    DEC -->|batched writes| PG[("PostgreSQL<br/>+ pgvector")]
    PG --> SQLR["SQL reports"] --> AG
    API --> UI["Next.js dashboard"]
    MCP["MCP server"] -->|REST| API
    PG --> BI["Excel / Power BI"]
    LLM["Groq LLM"] --> RG & AG
```

## Results

Synthetic data. Evaluated on the **final 9 days**, which the model never saw (117,689 payments, 2.2% fraud).

| Transaction model | Logistic regression (baseline) | **XGBoost** |
|---|---|---|
| PR-AUC | 0.956 | **0.993** |
| Fraud caught at REVIEW threshold | 96.5% | **99.6%** |
| Alert precision at REVIEW threshold | 69.0% | **73.0%** |
| Fraud caught at BLOCK threshold (≥97% precision target) | 70.3% | **92.9%** |
| Collect-scam recall (hardest pattern) | 84.9% | **96.8%** |
| Fraud value caught | 96.6% | **99.9%** |

| Other components | Result |
|---|---|
| Effect of adding the NLP note feature | collect-scam recall 90.9% → 96.8% (XGBoost) |
| NLP note model on its own (customer payments with notes) | PR-AUC 0.80 |
| Fraud rings found by the graph engine | **23 of 23**, 100% of ring accounts, 83% precision, 95% purity |
| Regression forecast of hourly payment volume | R² 0.986, MAE 22 (vs 26 for "same hour yesterday") |
| Live serving latency (server side) | p50 0.8 ms · p95 1.3 ms · p99 2.0 ms |
| Live replay, 20,000 payments | 100% of fraud flagged, 72% alert precision |

PR-AUC is the headline metric, not accuracy: a model that approves everything would be 97.8% "accurate" here.

> **Honest caveats:** the data is synthetic, so these numbers are much higher than a real bank would see. Hourly *fraud* volume turned out to be unforecastable (negative R²) because attacks come in bursts, not on a calendar. Payment volume, which drives analyst workload, is very predictable.

## The AI investigator copilot

| AI case report for an alert | SQL reports on PostgreSQL |
|---|---|
| ![AI case report](docs/screenshots/ai-case-report.png) | ![SQL reports](docs/screenshots/sql-reports.png) |

**Case reports** (`POST /copilot/report`) are a LangGraph workflow:

```
gather_facts ─▶ retrieve_playbooks ─▶ draft ─▶ verify ──(problems, 1 retry)──▶ draft
   (tools)        (RAG, pgvector)      (LLM)    (guardrail)  └─(ok)─▶ report
```

- **Grounding:** the LLM sees only facts gathered by tools (transaction, payer, payee, ring) and retrieved playbook passages, and must cite passages like `[02_collect_request_scams#3]`.
- **Guardrail:** `verify` rejects drafts that mention any account or transaction ID not in the facts, cite passages that weren't retrieved, or miss required sections. After one failed retry, it falls back to a deterministic template report built from the same facts.
- **No API key?** Reports still work in template mode, so the demo never breaks.

**Chat agent** (`POST /copilot/ask`, *AI copilot* page): a LangGraph tool-calling loop with 8 tools (alerts, transactions, accounts, rings, live stats, SQL reports, playbook search).

**MCP server:** the same tools are available to any MCP client:

```json
{"mcpServers": {"upi-sentinel": {"command": "python", "args": ["-m", "sentinel.copilot.mcp_server"],
                                 "cwd": "/path/to/upi-sentinel"}}}
```

**Knowledge base:** six investigation playbooks written for this project (account takeover, collect scams, money mules, money cycling, escalation, signal glossary), chunked by section into 25 passages. Embeddings are 384-dimensional: a hashed word + character n-gram embedder works offline by default, and `EMBEDDINGS_MODEL=sentence-transformers/all-MiniLM-L6-v2` swaps in neural embeddings of the same size. Vectors are searched with pgvector's cosine distance, or in memory when the extension isn't installed.

## Dashboard and tools

| Fraud-ring graph | Testing a collect-request scam (NLP reason on top) |
|---|---|
| ![Fraud rings](docs/screenshots/rings.png) | ![Test a payment](docs/screenshots/test-payment.png) |

| Streamlit Model Lab | Alert explanation |
|---|---|
| ![Model Lab](docs/screenshots/model-lab.png) | ![Alert](docs/screenshots/alert.png) |

- **Next.js dashboard:** overview (live KPIs, chart, rings, alerts), fraud-ring graph, test-a-payment scenarios, account lookup, AI copilot, SQL reports. One button replays the held-out days as live traffic.
- **Streamlit Model Lab** (`make lab`): move the REVIEW/BLOCK thresholds and see fraud caught, false alarms and analyst-hours per day change. Also PR/ROC curves, confusion matrix, an NLP note tester and the workload forecast.
- **EDA notebook** (`notebooks/01_eda.ipynb`): each finding is linked to the modelling decision it drove.
- **Excel report** (`reports/UPI_Sentinel_Fraud_Report.xlsx`): KPI summary built from live formulas (SUM, IFERROR, INDEX/MATCH), daily, type, channel and hour sheets with charts, rings, and a model scorecard.
- **Power BI:** star schema (`fact_payments`, `dim_date`, `dim_account`, `dim_channel`) plus relationships, DAX measures and a page layout in [docs/powerbi.md](docs/powerbi.md).

## Quick start

Needs Python 3.11+ and Node.js 20+.

```bash
make install           # Python + dashboard packages
make pipeline          # simulate → train (NLP + XGBoost) → rings → forecast → Excel/Power BI (~1 min)
make serve             # terminal 1: API on :8000  (docs at /docs)
make dashboard         # terminal 2: dashboard on :3000 → press "Start live stream"
make lab               # optional: Streamlit Model Lab on :8501
```

**With PostgreSQL** (enables SQL reports and saved case reports):

```bash
export DATABASE_URL=postgresql+psycopg://postgres@localhost:5432/sentinel
make db                # create schema, bulk-load history + fraud reports
make serve
```

**With the LLM copilot:** get a free key at console.groq.com, then `export GROQ_API_KEY=gsk_...` before `make serve`. The default model is `openai/gpt-oss-120b`; override it with `GROQ_MODEL`.

**Everything in Docker** (PostgreSQL + pgvector, API, dashboard, Model Lab):

```bash
docker compose up --build      # :3000 dashboard · :8000 API · :8501 lab · :5432 Postgres
```

**Azure:** `./deploy/azure/deploy.sh` deploys to Azure Container Apps. Images are built in Azure Container Registry, and Azure Database for PostgreSQL with pgvector is optional. See [docs/deploy-azure.md](docs/deploy-azure.md).

## API

| Endpoint | Purpose |
|---|---|
| `POST /transactions/score` | Score a payment (incl. its note): decision, probability, reasons |
| `GET /transactions/{id}` · `GET /alerts` | One scored payment · recent REVIEW/BLOCK payments |
| `GET /rings` · `GET /rings/{id}` | Detected rings · one ring with graph data |
| `GET /accounts/{id}` | Behaviour, suspected role, ring membership, recent payments |
| `GET /analytics` · `GET /analytics/{name}` | Saved SQL reports on PostgreSQL |
| `POST /copilot/report` | LangGraph case report for a transaction or ring |
| `POST /copilot/ask` | Tool-calling agent (needs `GROQ_API_KEY`) |
| `GET /copilot/search` · `GET /copilot/status` | RAG search over playbooks · copilot configuration |
| `GET /stats` · `GET /timeline` | Decision counts, latency, hourly timeline |
| `POST /demo/start` · `/demo/stop` · `GET /demo/status` | Live replay of the held-out days |

## How the detection works

**Features** (`sentinel/features.py`, 29 in total) are computed one payment at a time from *earlier* payments only. The same code serves training and live scoring, so there is no training/serving skew. They cover amount behaviour (per-payer z-score), velocity (10 min / 1 h / 24 h), device and location (new device, accounts per phone, new city), payee risk (account age, distinct payers, forwarding ratio), pass-through (forwarding money just received), and the payment note (NLP scam-likeness). Late, out-of-order events are handled safely.

**Model** (`sentinel/model.py`): the NLP model is trained on the fit window only, then becomes a feature. XGBoost uses class weighting. The REVIEW threshold targets ≥60% precision and BLOCK targets ≥97% precision, both tuned on a 4-day validation window that sits before the test period.

**Graph engine** (`sentinel/graph.py`): suspicious payments become edges. Roles come from the direction of money (victim, mule, cash-out). An account only counts as a mule with corroboration: several suspicious payments in, a shared phone, a place in a money loop, or money received from a confirmed mule. This rule raised ring precision from 62% to over 80%. Rings are connected groups, and directed cycles reveal money cycling.

**Database** (`sql/schema.sql`): `transactions` (history + live, with score, decision and JSONB reasons), `fraud_reports` (ground truth arriving later), `accounts`, `rings`, `ring_members`, `case_reports`, `kb_chunks` (pgvector), and reporting views. Live writes go through a background batching writer, so the database never slows scoring.

## Project structure

```
sentinel/
  simulator.py   synthetic UPI traffic, 4 fraud patterns, payment notes
  features.py    online feature store (shared by training and serving)
  nlp.py         payment-note scam classifier
  model.py       training, evaluation, thresholds, SHAP explanations
  graph.py       fraud-ring detection and evaluation
  forecast.py    Ridge regression workload forecast
  db.py          PostgreSQL schema, COPY loader, batched writer, analytics
  reports.py     Excel report + Power BI star schema
  api.py         FastAPI service
  copilot/       knowledge base + RAG, LLM, LangGraph report workflow, agent, MCP server
sql/             schema.sql + analytics/*.sql (named reports)
dashboard/       Next.js + TypeScript investigator dashboard
lab/app.py       Streamlit Model Lab
notebooks/       executed EDA notebook (+ the script that builds it)
deploy/azure/    Azure Container Apps deployment script
tests/           unit, API, database, pgvector, copilot (scripted fake LLM) and analytics tests
```

## Roadmap
- [x] Investigator dashboard with interactive ring graph
- [x] PostgreSQL storage, SQL analytics, pgvector RAG
- [x] AI copilot: LangGraph case reports, tool-calling agent, MCP server
- [ ] Kafka (Redpanda) event stream between producer and scorer
- [ ] MLflow experiment tracking, drift detection and automatic retraining
- [ ] Redis-backed feature store so the API can run several replicas

## Limitations
- **Synthetic data.** The patterns are realistic but simplified, real fraudsters adapt, and real metrics would be much lower.
- **Single-replica state.** The feature store and scored log live in API memory. Production would use Redis or Postgres.
- **Clean labels.** Here every fraud is eventually reported, but real labels arrive late and some fraud is never reported.
- **Illustrative playbooks.** The copilot's playbooks are written for this project. They are not bank or regulator documents.
