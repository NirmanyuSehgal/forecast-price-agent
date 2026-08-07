from __future__ import annotations

import os  # noqa: I001
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from pydantic import BaseModel
from slowapi.errors import RateLimitExceeded

from . import service
from .api_errors import (
    AppError,
    RunNotAwaitingApprovalError,
    RunNotFoundError,
    app_error_handler,
)
from .auth import (
    AuthContext,
    Role,
    authenticate,
    create_test_key,
    dev_endpoints_enabled,
    load_keys,
    require_role,
)
from .auth_api import router as auth_router
from .config_loader import load_domain_config
from .merchant_api import router as merchant_router
from .ratelimit import limiter
from .utils.logging import get_logger

logger = get_logger("api")


def _ensure_run_owned(run_id: str, merchant_id: str | None) -> None:
    """Ensure the run exists and is owned by the caller (raises RunNotFoundError).

    Platform-level keys (merchant_id=None) can access any run; merchants can
    only access their own. An unowned run is indistinguishable from a missing
    one (404) to avoid leaking tenant existence.
    """
    from .utils.persistence import get_db

    run = get_db().get_run(run_id)
    if run is None:
        raise RunNotFoundError(run_id)
    if merchant_id is not None and run.get("merchant_id") != merchant_id:
        raise RunNotFoundError(run_id)


# ---------------------------------------------------------------------------
# Rate limiter (shared instance from .ratelimit)
# ---------------------------------------------------------------------------


@asynccontextmanager
async def lifespan(app: FastAPI):
    from .utils.persistence import init_db

    service.set_run_env()
    init_db(service._db_path())
    load_keys()
    logger.info("api_startup")
    yield


app = FastAPI(
    title="Forecast & Price Optimization API",
    version="0.2.0",
    lifespan=lifespan,
)
app.state.limiter = limiter
app.add_exception_handler(AppError, app_error_handler)  # type: ignore[arg-type]
app.include_router(auth_router)
app.include_router(merchant_router)


def _rate_limit_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    return JSONResponse(
        status_code=429,
        content={
            "error": {
                "code": "RATE_LIMIT_EXCEEDED",
                "message": f"Rate limit exceeded: {exc.detail}",
            }
        },
    )


app.add_exception_handler(RateLimitExceeded, _rate_limit_handler)  # type: ignore[arg-type]

# ---------------------------------------------------------------------------
# CORS
# ---------------------------------------------------------------------------
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.environ.get(
        "FPA_CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000"
    ).split(","),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------------------------------------------------------------------
# Prometheus metrics
# ---------------------------------------------------------------------------
REQUEST_COUNT = Counter(
    "api_requests_total", "Total API requests", ["method", "endpoint", "status"]
)
MERCHANT_REQUESTS = Counter(
    "api_requests_by_merchant",
    "API requests broken down by merchant",
    ["merchant_id", "endpoint"],
)
REQUEST_LATENCY = Histogram("api_request_seconds", "API request latency", ["endpoint"])


def _count(status: int, method: str, endpoint: str) -> None:
    REQUEST_COUNT.labels(method=method, endpoint=endpoint, status=status).inc()


def _count_merchant(merchant_id: str | None, endpoint: str) -> None:
    MERCHANT_REQUESTS.labels(merchant_id=merchant_id or "system", endpoint=endpoint).inc()


# ---------------------------------------------------------------------------
# Request / response models
# ---------------------------------------------------------------------------
class ApprovalRequest(BaseModel):
    approved: bool
    reviewer: str | None = None
    reason: str | None = None


# ---------------------------------------------------------------------------
# Health & observability (no auth required)
# ---------------------------------------------------------------------------
@app.get("/health")
@limiter.exempt
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/readyz")
@limiter.exempt
def readiness() -> dict[str, Any]:
    """Readiness probe: DB reachable, encryption key usable, data dir writable."""
    from pathlib import Path

    from .utils.crypto import decrypt_secret, encrypt_secret
    from .utils.persistence import get_db

    checks: dict[str, Any] = {}
    ok = True

    try:
        get_db().get_run("__readiness_probe__")
        checks["database"] = {"status": "ok"}
    except Exception as exc:  # noqa: BLE001
        checks["database"] = {"status": "error", "detail": str(exc)}
        ok = False

    try:
        decrypt_secret(encrypt_secret("readiness"))
        checks["encryption"] = {"status": "ok"}
    except Exception as exc:  # noqa: BLE001
        checks["encryption"] = {"status": "error", "detail": str(exc)}
        ok = False

    data_dir = Path(service._db_path()).parent
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        probe = data_dir / ".readyz_probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        checks["data_dir"] = {"status": "ok"}
    except Exception as exc:  # noqa: BLE001
        checks["data_dir"] = {"status": "error", "detail": str(exc)}
        ok = False

    return {"status": "ok" if ok else "error", "checks": checks}


def _metrics_auth(request: Request) -> AuthContext | None:
    """Gate /metrics behind authentication in production; open in dev."""
    if not dev_endpoints_enabled():
        return authenticate(request)
    return None


@app.get("/metrics")
@limiter.exempt
def metrics(
    request: Request,
    _auth: AuthContext | None = Depends(_metrics_auth),
) -> Any:
    from fastapi import Response

    data = generate_latest()
    return Response(content=data, media_type=CONTENT_TYPE_LATEST)


@app.get("/")
@limiter.exempt
def ui() -> Any:
    from fastapi.responses import FileResponse

    return FileResponse(os.path.join(os.path.dirname(__file__), "ui", "approval.html"))


@app.get("/ui/approval")
@limiter.exempt
def approval_ui() -> Any:
    from fastapi.responses import FileResponse

    return FileResponse(os.path.join(os.path.dirname(__file__), "ui", "approval.html"))


# ---------------------------------------------------------------------------
# Protected endpoints — request first (for slowapi), then deps, then params
# ---------------------------------------------------------------------------
@app.post("/runs", status_code=202)
@limiter.limit("10/minute")
def create_run(
    request: Request,
    _auth: AuthContext = Depends(require_role(Role.ANALYST)),
    domain: str | None = Query(default=None, description="Domain name (e.g. 'retail')"),
    store_id: str | None = Query(default=None, description="Store to run against"),
) -> dict[str, Any]:
    """Start a new pipeline run. Requires ``analyst`` role or higher."""
    if domain is not None:
        try:
            load_domain_config(f"config/domains/{domain}.yaml")
        except FileNotFoundError:
            _count(422, "POST", "/runs")
            raise HTTPException(
                status_code=422,
                detail={
                    "error": {
                        "code": "DOMAIN_NOT_FOUND",
                        "message": f"Domain config '{domain}' not found.",
                        "details": {"domain": domain},
                    }
                },
            ) from None

    if store_id is not None:
        from .utils.persistence import get_db

        store = get_db().get_store(store_id)
        if store is None or (
            _auth.merchant_id is not None and store["merchant_id"] != _auth.merchant_id
        ):
            _count(404, "POST", "/runs")
            raise HTTPException(
                status_code=404,
                detail={
                    "error": {
                        "code": "STORE_NOT_FOUND",
                        "message": f"Store '{store_id}' not found.",
                    }
                },
            )

    try:
        run_id = service.start_run(
            merchant_id=_auth.merchant_id,
            store_id=store_id,
            domain=domain,
        )
    except Exception as exc:  # noqa: BLE001
        logger.error("run_failed", error=str(exc))
        _count(500, "POST", "/runs")
        raise HTTPException(
            status_code=500,
            detail={
                "error": {
                    "code": "PIPELINE_FAILED",
                    "message": str(exc),
                }
            },
        ) from None
    _count(202, "POST", "/runs")
    _count_merchant(_auth.merchant_id, "POST /runs")
    return service.get_run(run_id, merchant_id=_auth.merchant_id)


@app.get("/runs")
@limiter.limit("100/minute")
def list_runs(
    request: Request,
    _auth: AuthContext = Depends(authenticate),
    limit: int = Query(default=50, le=200),
) -> list[dict[str, Any]]:
    """List runs visible to the caller.

    Merchants see only their own runs; platform keys see all runs.
    """
    _count(200, "GET", "/runs")
    _count_merchant(_auth.merchant_id, "GET /runs")
    return service.list_runs(merchant_id=_auth.merchant_id, limit=limit)


@app.get("/runs/{run_id}")
@limiter.limit("100/minute")
def get_run(
    request: Request,
    run_id: str,
    _auth: AuthContext = Depends(authenticate),
) -> dict[str, Any]:
    """Get run details. Any authenticated role can access (own tenant only)."""
    try:
        run = service.get_run(run_id, merchant_id=_auth.merchant_id)
    except KeyError:
        _count(404, "GET", f"/runs/{run_id}")
        raise RunNotFoundError(run_id) from None
    _count(200, "GET", f"/runs/{run_id}")
    return run


@app.get("/runs/{run_id}/artifacts/{key}")
@limiter.limit("100/minute")
def get_artifact_data(
    request: Request,
    run_id: str,
    key: str,
    _auth: AuthContext = Depends(authenticate),
) -> dict[str, Any]:
    """Fetch a specific artifact (DataFrame) as JSON records.

    Valid keys: raw_data, feature_data, prices, evaluation, approved_prices.
    """
    from .utils.persistence import get_db

    _ensure_run_owned(run_id, _auth.merchant_id)
    db = get_db()
    if not db.has_artifact(run_id, key):
        _count(404, "GET", f"/runs/{run_id}/artifacts/{key}")
        raise HTTPException(
            status_code=404,
            detail={
                "error": {
                    "code": "ARTIFACT_NOT_FOUND",
                    "message": f"Artifact '{key}' not found for run {run_id}",
                }
            },
        )
    df = db.get_artifact(run_id, key)
    if df is None:
        _count(404, "GET", f"/runs/{run_id}/artifacts/{key}")
        raise HTTPException(
            status_code=404,
            detail={
                "error": {
                    "code": "ARTIFACT_READ_ERROR",
                    "message": f"Could not read artifact '{key}'",
                }
            },
        )
    _count(200, "GET", f"/runs/{run_id}/artifacts/{key}")
    return {
        "run_id": run_id,
        "key": key,
        "rows": len(df),
        "columns": list(df.columns),
        "data": df.to_dict(orient="records"),
    }


@app.get("/ui/dashboard")
@limiter.exempt
def dashboard_ui() -> Any:
    """Return information about the Streamlit dashboard."""
    return {
        "message": "Streamlit dashboard available",
        "command": "streamlit run src/dashboard/app.py",
        "api_base": "/",
    }


@app.post("/runs/{run_id}/approve")
@limiter.limit("20/minute")
def approve_run(
    request: Request,
    run_id: str,
    body: ApprovalRequest,
    _auth: AuthContext = Depends(require_role(Role.APPROVER)),
) -> dict[str, Any]:
    """Approve or reject a paused run. Requires ``approver`` role or higher."""
    try:
        result = service.resume_run(
            run_id,
            body.model_dump(),
            reviewer=body.reviewer or "api",
            merchant_id=_auth.merchant_id,
        )
    except KeyError:
        _count(404, "POST", f"/runs/{run_id}/approve")
        raise RunNotFoundError(run_id) from None
    except ValueError:
        _count(409, "POST", f"/runs/{run_id}/approve")
        raise RunNotAwaitingApprovalError(run_id, "unknown") from None
    _count(200, "POST", f"/runs/{run_id}/approve")
    return result


@app.delete("/runs/{run_id}")
@limiter.limit("10/minute")
def delete_run(
    request: Request,
    run_id: str,
    _auth: AuthContext = Depends(require_role(Role.ADMIN)),
) -> dict[str, str]:
    """Delete a run and all its artifacts. Requires ``admin`` role."""
    try:
        service.delete_run(run_id, merchant_id=_auth.merchant_id)
    except KeyError:
        _count(404, "DELETE", f"/runs/{run_id}")
        raise RunNotFoundError(run_id) from None
    _count(200, "DELETE", f"/runs/{run_id}")
    return {"status": "deleted", "run_id": run_id}


# ---------------------------------------------------------------------------
# Dev helpers
# ---------------------------------------------------------------------------
@app.post("/auth/dev-key")
@limiter.exempt
def generate_dev_key() -> dict[str, str]:
    """Generate a temporary dev API key (disabled in production)."""
    if not dev_endpoints_enabled():
        raise HTTPException(status_code=404, detail="Not found")
    key = create_test_key(Role.ADMIN)
    return {"api_key": key, "role": "admin"}


# ---------------------------------------------------------------------------
# Scheduler management (admin only)
# ---------------------------------------------------------------------------
@app.get("/scheduler/status")
@limiter.limit("30/minute")
def scheduler_status(
    request: Request,
    _auth: AuthContext = Depends(authenticate),
) -> dict[str, Any]:
    """Get current scheduler status and next run time."""
    from .scheduler_app import get_scheduler_status

    _count(200, "GET", "/scheduler/status")
    return get_scheduler_status()


@app.post("/scheduler/start")
@limiter.limit("5/minute")
def scheduler_start(
    request: Request,
    _auth: AuthContext = Depends(require_role(Role.ADMIN)),
) -> dict[str, Any]:
    """Start the scheduler. Requires ``admin`` role."""
    from .scheduler_app import start_scheduler

    start_scheduler()
    _count(200, "POST", "/scheduler/start")
    return {"status": "started"}


@app.post("/scheduler/stop")
@limiter.limit("5/minute")
def scheduler_stop(
    request: Request,
    _auth: AuthContext = Depends(require_role(Role.ADMIN)),
) -> dict[str, Any]:
    """Stop the scheduler. Requires ``admin`` role."""
    from .scheduler_app import shutdown_scheduler

    shutdown_scheduler()
    _count(200, "POST", "/scheduler/stop")
    return {"status": "stopped"}
