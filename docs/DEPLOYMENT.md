# Deployment Guide

## Prerequisites

- Python 3.13+ (backend) and Node.js 22+ (frontend) for local development
- Docker & Docker Compose (for containerized deployment)
- 4 GB RAM minimum (Chronos-2 model requires ~2 GB)

## Local Development

```bash
# Backend: install, test, run
pip install -e ".[dev]"
pytest -q
python -m src
# API at http://localhost:8000, docs at http://localhost:8000/docs

# Frontend: install and run (separate terminal)
cd frontend
cp .env.example .env.local      # set API_BASE=http://localhost:8000
npm install
npm run dev
# Dashboard at http://localhost:3000 (proxies /api/* to the backend)
```

In local dev, when `FPA_API_KEYS` is unset the API generates a random admin key
and logs it at startup (`dev_api_key_generated`). Use it as the `X-API-Key`
header, or `POST /auth/dev-key` for a fresh admin key.

## Production Mode

Set `FPA_ENV=production` to enforce secure defaults:

| Behavior                              | Development            | `FPA_ENV=production`            |
|---------------------------------------|------------------------|---------------------------------|
| `FPA_API_KEYS`                        | optional (dev key)     | **required** (fail-fast)        |
| `FPA_ENCRYPTION_KEY`                  | optional (auto file)   | **required** (fail-fast)        |
| `/auth/dev-key` and dev endpoints     | enabled                | disabled                        |
| `/metrics`                            | open                   | requires authentication         |

`FPA_ENABLE_DEV_ENDPOINTS=true|false` explicitly overrides the dev-endpoint
default. Generate an encryption key with:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Never rotate `FPA_ENCRYPTION_KEY` without re-encrypting stored store tokens —
existing Shopify/REST credentials become undecryptable.

## Docker Deployment

### Quick Start

```bash
# Build and start API + frontend
cp .env.example .env   # then fill in FPA_API_KEYS / FPA_ENCRYPTION_KEY
docker compose up --build

# With scheduler enabled
ENABLE_SCHEDULER=true docker compose up --build
```

### Services

| Service   | Port | Description                          |
|-----------|------|--------------------------------------|
| api       | 8000 | REST API + Swagger docs              |
| frontend  | 3000 | Next.js dashboard (BFF proxy to API) |

The API image runs as the unprivileged `fpa` user (`entrypoint.sh` fixes the
ownership of a root-owned named volume on startup).

### Scheduler

The scheduler runs inside the API process and must run as a **single worker**
(`API_WORKERS=1`). Running multiple workers with `ENABLE_SCHEDULER=true`
duplicates scheduled runs. Scheduler is **off by default**; enable via
`ENABLE_SCHEDULER=true` or `settings.scheduler.enabled`.

### Health & Readiness

- `GET /health` — liveness (no dependencies)
- `GET /readyz` — readiness: checks the database, encryption key usability,
  and writable data dir. Docker Compose uses it for the API healthcheck and
  `depends_on` ordering.

### Persistent Data

The `fpa-data` Docker volume stores:
- `data/fpa.db` — run metadata + artifact references
- `data/runs/{run_id}/` — Parquet artifacts per run
- `data/checkpoints/` — LangGraph checkpoint files
- `data/encryption.key` — dev-only fallback key (unset in production)

```bash
# Backup
docker run --rm -v fpa-data:/data -v $(pwd):/backup alpine \
    tar czf /backup/fpa-backup.tar.gz -C /data .

# Restore
docker run --rm -v fpa-data:/data -v $(pwd):/backup alpine \
    tar xzf /backup/fpa-backup.tar.gz -C /data
```

## Environment Variables

Copy `.env.example` to `.env` and configure:

| Variable                     | Required | Default          | Description                          |
|------------------------------|----------|------------------|--------------------------------------|
| `API_HOST` / `API_PORT`      | No       | `0.0.0.0` / `8000`| API listen address / port            |
| `API_WORKERS`                | No       | `1`              | uvicorn workers (keep 1 with scheduler) |
| `FPA_ENV`                    | No       | —                | `production` enables secure defaults |
| `FPA_API_KEYS`               | prod     | (dev key)        | Comma-separated `key:role` pairs     |
| `FPA_ENCRYPTION_KEY`         | prod     | (dev file)       | Fernet key for store tokens          |
| `FPA_ENABLE_DEV_ENDPOINTS`   | No       | dev:on/prod:off  | Toggle `/auth/dev-key` etc.          |
| `FPA_CORS_ORIGINS`           | No       | localhost:3000   | Allowed CORS origins (comma list)    |
| `FPA_FRONTEND_ORIGIN`        | No       | —                | Next.js origin for magic links       |
| `ENABLE_SCHEDULER`           | No       | `false`          | Start cron scheduler (single worker) |
| `FPA_EMAIL_PROVIDER`         | No       | `console`        | `console` \| `smtp` \| `resend`      |
| `FPA_SMTP_HOST`              | smtp     | —                | SMTP server                          |
| `FPA_SMTP_PORT`              | No       | `587`            | SMTP port (STARTTLS)                 |
| `FPA_SMTP_USER`/`PASSWORD`   | No       | —                | SMTP auth                            |
| `FPA_RESEND_API_KEY`         | resend   | —                | Resend API key                       |
| `FPA_GOOGLE_CLIENT_ID`/`SECRET` | No    | —                | Google OAuth                         |
| `FPA_SHOPIFY_CLIENT_ID`/`SECRET` | No   | —                | Shopify OAuth                        |
| `FPA_BASE_URL`               | No       | `http://localhost:8000` | Public API base for magic links |
| `SQL_URI`                    | No       | —                | SQL connector connection string      |
| `REST_TOKEN`                 | No       | —                | REST API bearer token                |
| `SHOPIFY_STORE_DOMAIN`       | No       | —                | Shopify store domain                 |
| `SHOPIFY_ACCESS_TOKEN`       | No       | —                | Shopify Admin API token              |
| `MLFLOW_TRACKING_URI`        | No       | —                | MLflow tracking server               |

### Authentication & Roles

All `/runs` endpoints require an `X-API-Key` header (platform key from
`FPA_API_KEYS`, or a per-merchant key) or an `Authorization: Bearer <session>`
header (merchant UI session). Role hierarchy (highest to lowest):
`admin` > `approver` > `analyst` > `viewer`.

| Role     | List | Create | Approve | Delete |
|----------|------|--------|---------|--------|
| viewer   | yes  | no     | no      | no     |
| analyst  | yes  | yes    | no      | no     |
| approver | yes  | yes    | yes     | no     |
| admin    | yes  | yes    | yes     | yes    |

## API Reference

### Core Endpoints

| Method | Path                       | Auth     | Description                    |
|--------|----------------------------|----------|--------------------------------|
| GET    | `/health`                  | none     | Liveness check                 |
| GET    | `/readyz`                  | none     | Readiness check                |
| GET    | `/metrics`                 | prod:auth| Prometheus metrics             |
| POST   | `/runs`                    | analyst+ | Start a pipeline run           |
| GET    | `/runs`                    | viewer+  | List runs                      |
| GET    | `/runs/{id}`               | viewer+  | Get run details + summary      |
| GET    | `/runs/{id}/artifacts/{k}` | viewer+  | Fetch artifact data as JSON    |
| POST   | `/runs/{id}/approve`       | approver+| Approve or reject HITL pause   |
| DELETE | `/runs/{id}`               | admin    | Delete run + artifacts         |

### Merchant & Store Endpoints

| Method | Path                          | Auth  | Description                      |
|--------|-------------------------------|-------|----------------------------------|
| GET    | `/merchants/me`               | any   | Merchant profile + stores        |
| POST   | `/merchants/me/stores`        | any   | Register a store (SQL/REST/Shopify/CSV) |
| GET    | `/merchants/me/stores/{id}/health` | any | Store connector health check |
| DELETE | `/merchants/me/stores/{id}`   | any   | Delete a store                   |

### Scheduler Endpoints

| Method | Path               | Auth  | Description           |
|--------|--------------------|-------|-----------------------|
| GET    | `/scheduler/status`| any   | Scheduler status      |
| POST   | `/scheduler/start` | admin | Start scheduler       |
| POST   | `/scheduler/stop`  | admin | Stop scheduler        |

### Dev Endpoints (disabled in production)

| Method | Path           | Auth | Description              |
|--------|----------------|------|--------------------------|
| POST   | `/auth/dev-key`| none | Generate temp admin key  |

## Architecture

```
src/
  api.py              FastAPI application
  auth.py             API key / session authentication + RBAC
  auth_api.py         Merchant auth flows (register, magic link, OAuth)
  merchant_api.py     Merchant profile + store management
  service.py          Business logic layer (run CRUD)
  scheduler_app.py    APScheduler cron integration
  config_loader.py    YAML config loading
  state.py            TypedDict pipeline state
  connectors/         Data source adapters (SQL, REST, Shopify, CSV, synthetic)
  graph/              LangGraph pipeline nodes
  agents/             LLM supervisor + HITL agents
  models/             Pydantic data contracts
  ui/                 Static HTML approval console
  utils/
    logging.py        Structlog JSON logging
    persistence.py    SQLite database (WAL mode)
    crypto.py         Fernet encryption for store credentials
    run_store.py      Disk-backed artifact storage
```

The dashboard is a Next.js app in `frontend/` that proxies `/api/*` to this
backend (see `frontend/README.md`).

## Pipeline Flow

1. **Ingest** — Connector fetches data → normalized DataFrame
2. **Feature Eng** — Lags, rolling stats, calendar features, promotions
3. **Forecast** — Chronos-2 (zero-shot) + LightGBM (supervised) ensemble
4. **Elasticity** — EconML DML causal price elasticity estimation
5. **Optimize** — SciPy constrained optimization for revenue-maximizing prices
6. **Simulate** — Compare optimized vs baseline scenario
7. **Evaluate** — Backtest, drift detection (PSI/KS), conformal intervals, SHAP
8. **Supervisor** — LLM agent reviews metrics, routes approve/skip
9. **HITL** — Pauses for human approval (configurable)
10. **Publish** — Writes approved prices to output

## Troubleshooting

**Port conflict**: Change `API_PORT` / `FRONTEND_PORT` in `.env`.

**Scheduler not running**: Set `ENABLE_SCHEDULER=true` (and keep `API_WORKERS=1`).

**Startup fails with "FPA_API_KEYS must be set"**: You're running with
`FPA_ENV=production`; provide at least one `key:role` pair in `FPA_API_KEYS`.

**Startup fails with "FPA_ENCRYPTION_KEY must be set"**: Set the Fernet key in
`FPA_ENCRYPTION_KEY` (see "Production Mode").

**Store tokens unreadable after restart**: The encryption key changed or the
`data/encryption.key` file (dev fallback) was lost. Always pin
`FPA_ENCRYPTION_KEY` in production.

**Out of memory**: Chronos-2 uses ~2 GB RAM. Reduce `n_entities` in
`config/connectors.yaml` for lighter runs.

**SQLite locked**: The platform uses WAL mode with busy timeouts. If you see
`database is locked`, ensure only one API process accesses `data/fpa.db` at a
time (single worker, one container).
