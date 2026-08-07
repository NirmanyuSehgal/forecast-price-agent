# Forecast & Price Optimization Agent

Production-ready agentic platform for **demand forecasting** and **price optimization**
built on time-series foundation models (Chronos-2) and a LangGraph multi-agent
orchestration layer. Generic and multi-domain — works for retail, CPG, e-commerce,
and beyond.

## Highlights

- **Chronos-2 + LightGBM** ensemble forecasting with probabilistic intervals
- **EconML DML** causal price elasticity estimation (handles endogeneity)
- **SciPy constrained optimizer** for revenue-maximizing price recommendations
- **Conformal calibration** for statistically valid prediction intervals
- **SHAP feature importance** for model explainability
- **Drift detection** (PSI + KS tests) with automated supervisor routing
- **Human-in-the-loop** approval gate with role-based access control
- **5 data connectors**: SQL, REST, Shopify, CSV, synthetic
- **Next.js dashboard** with run history, forecasts, pricing, and drift views
- **REST API** with FastAPI, rate limiting, Prometheus metrics
- **APScheduler** cron-based daily pipeline runs
- **Docker** multi-stage build with one-command deployment

## Quickstart

```bash
pip install -e ".[dev]"
pytest -q                              # 264 tests
ruff check src tests && mypy src       # lint + type
python -m src                          # API at :8000

cd frontend
cp .env.example .env.local
npm install && npm run dev             # Dashboard at :3000
```

## Docker

```bash
docker compose up --build              # API + frontend
ENABLE_SCHEDULER=true docker compose up --build  # with cron scheduler
```

For production, set `FPA_ENV=production` and provide `FPA_API_KEYS` +
`FPA_ENCRYPTION_KEY` (see [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)).

## API

| Method | Path                       | Description               |
|--------|----------------------------|---------------------------|
| GET    | `/health`                  | Liveness check            |
| GET    | `/readyz`                  | Readiness check           |
| GET    | `/metrics`                 | Prometheus metrics        |
| POST   | `/runs`                    | Start pipeline run        |
| GET    | `/runs`                    | List runs                 |
| GET    | `/runs/{id}`               | Run details + summary     |
| GET    | `/runs/{id}/artifacts/{k}` | Fetch artifact as JSON    |
| POST   | `/runs/{id}/approve`       | Approve/reject HITL pause |
| DELETE | `/runs/{id}`               | Delete run                |
| GET    | `/merchants/me`            | Merchant profile + stores |
| GET    | `/scheduler/status`        | Scheduler status          |
| POST   | `/scheduler/start`         | Start scheduler (admin)   |
| POST   | `/scheduler/stop`          | Stop scheduler (admin)    |

Interactive docs at `http://localhost:8000/docs`.

## Architecture

```
config/              Domain adapters, connector definitions, global settings
src/                 Package source
  connectors/        SQL, REST, Shopify, CSV, synthetic adapters
  graph/             LangGraph pipeline nodes (ingest → feature → forecast → price)
  agents/            LLM supervisor + HITL agents
  api.py             FastAPI application (CORS, rate limiting, RBAC)
  auth.py            API key / session authentication + role hierarchy
  scheduler_app.py   APScheduler cron integration
  service.py         Business logic layer
  utils/             Logging, persistence, run store, encryption
frontend/            Next.js dashboard (BFF proxy to the API)
tests/               264 unit + integration tests
docs/                Deployment guide
Dockerfile           Multi-stage production build
docker-compose.yml   One-command deploy (API + frontend)
Makefile             lint / test / fmt / docker shortcuts
```

## Pipeline

1. **Ingest** — Connector fetches data → normalized DataFrame
2. **Feature Eng** — Lags, rolling stats, calendar, promotions
3. **Forecast** — Chronos-2 (zero-shot) + LightGBM ensemble with conformal intervals
4. **Elasticity** — EconML DML causal price elasticity
5. **Optimize** — SciPy constrained optimization
6. **Simulate** — Scenario comparison (optimized vs baseline)
7. **Evaluate** — Backtest, drift (PSI/KS), SHAP importance
8. **Supervisor** — LLM review + routing
9. **HITL** — Human approval gate (configurable)
10. **Publish** — Approved prices output

## Configuration

Copy `.env.example` to `.env`. Key variables:

| Variable               | Description                          |
|------------------------|--------------------------------------|
| `FPA_ENV`             | `production` enables secure defaults |
| `FPA_API_KEYS`         | `key:role` pairs for auth            |
| `FPA_ENCRYPTION_KEY`  | Fernet key for store credentials     |
| `ENABLE_SCHEDULER`     | Start cron scheduler                 |
| `SQL_URI`              | SQL warehouse connection             |
| `SHOPIFY_STORE_DOMAIN` | Shopify store                        |
| `MLFLOW_TRACKING_URI`  | MLflow server                        |

See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) for full reference.

## License

Internal use only.
