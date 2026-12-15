"""Phase 13 tests: Scheduler."""

from __future__ import annotations

import os
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _reset_scheduler_module() -> None:
    """Reset scheduler global state."""
    import src.scheduler_app as mod

    mod._scheduler = None
    mod._started_at = None


def _make_client() -> TestClient:
    from src.api import app

    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture(autouse=True)
def _clean_scheduler() -> None:
    """Ensure scheduler is stopped between tests."""
    _reset_scheduler_module()
    yield
    _reset_scheduler_module()


# ---------------------------------------------------------------------------
# get_scheduler_status
# ---------------------------------------------------------------------------
def test_status_not_running() -> None:
    """Status returns running=False when scheduler not started."""
    from src.scheduler_app import get_scheduler_status

    status = get_scheduler_status()
    assert status["running"] is False
    assert status["started_at"] is None
    assert status["next_run"] is None
    assert status["jobs"] == []


def test_status_has_config_fields() -> None:
    """Status includes enabled_config, cron, and domain."""
    from src.scheduler_app import get_scheduler_status

    status = get_scheduler_status()
    assert "enabled_config" in status
    assert "cron" in status
    assert isinstance(status["cron"], str)


# ---------------------------------------------------------------------------
# start_scheduler
# ---------------------------------------------------------------------------
def test_start_scheduler_creates_background_scheduler() -> None:
    """start_scheduler creates and starts a BackgroundScheduler."""
    from src.scheduler_app import get_scheduler_status, start_scheduler

    sched = start_scheduler()
    assert sched is not None
    status = get_scheduler_status()
    assert status["running"] is True
    assert len(status["jobs"]) > 0
    assert status["started_at"] is not None


def test_start_scheduler_idempotent() -> None:
    """Calling start_scheduler twice returns same instance."""
    from src.scheduler_app import start_scheduler

    s1 = start_scheduler()
    s2 = start_scheduler()
    assert s1 is s2


def test_start_scheduler_has_daily_pipeline_job() -> None:
    """Scheduler registers a job with id='daily_pipeline'."""
    from src.scheduler_app import start_scheduler

    sched = start_scheduler()
    job_ids = [j.id for j in sched.get_jobs()]
    assert "daily_pipeline" in job_ids


def test_status_next_run_populated() -> None:
    """Status includes a non-None next_run when running."""
    from src.scheduler_app import get_scheduler_status, start_scheduler

    start_scheduler()
    status = get_scheduler_status()
    assert status["next_run"] is not None


# ---------------------------------------------------------------------------
# shutdown_scheduler
# ---------------------------------------------------------------------------
def test_shutdown_scheduler() -> None:
    """shutdown_scheduler stops and clears the scheduler."""
    from src.scheduler_app import get_scheduler_status, shutdown_scheduler, start_scheduler

    start_scheduler()
    assert get_scheduler_status()["running"] is True
    shutdown_scheduler()
    assert get_scheduler_status()["running"] is False


def test_shutdown_scheduler_idempotent() -> None:
    """Calling shutdown_scheduler when already stopped is safe."""
    from src.scheduler_app import shutdown_scheduler

    shutdown_scheduler()
    shutdown_scheduler()


# ---------------------------------------------------------------------------
# _run_job
# ---------------------------------------------------------------------------
def test_run_job_success() -> None:
    """_run_job calls service.start_run."""
    from src.scheduler_app import _run_job

    with patch("src.scheduler_app.service") as mock_svc:
        mock_svc.start_run.return_value = "run-123"
        _run_job("retail")
        mock_svc.start_run.assert_called_once_with(domain="retail")


def test_run_job_swallows_exception() -> None:
    """_run_job does not raise even if service.start_run fails."""
    from src.scheduler_app import _run_job

    with patch("src.scheduler_app.service") as mock_svc:
        mock_svc.start_run.side_effect = RuntimeError("db down")
        _run_job("retail")


def test_run_job_default_domain() -> None:
    """_run_job with no domain passes domain=None."""
    from src.scheduler_app import _run_job

    with patch("src.scheduler_app.service") as mock_svc:
        mock_svc.start_run.return_value = "run-456"
        _run_job()
        mock_svc.start_run.assert_called_once_with(domain=None)


# ---------------------------------------------------------------------------
# API endpoints
# ---------------------------------------------------------------------------
def test_api_scheduler_status() -> None:
    """GET /scheduler/status returns status dict."""
    os.environ["FPA_API_KEYS"] = "testkey:admin"
    from src.auth import load_keys

    load_keys()
    client = _make_client()
    resp = client.get("/scheduler/status", headers={"X-API-Key": "testkey"})
    assert resp.status_code == 200
    body = resp.json()
    assert "running" in body
    assert "cron" in body


def test_api_scheduler_start_stop() -> None:
    """POST /scheduler/start then /scheduler/stop."""
    os.environ["FPA_API_KEYS"] = "testkey:admin"
    from src.auth import load_keys

    load_keys()
    client = _make_client()
    resp = client.post("/scheduler/start", headers={"X-API-Key": "testkey"})
    assert resp.status_code == 200
    assert resp.json()["status"] == "started"

    resp = client.post("/scheduler/stop", headers={"X-API-Key": "testkey"})
    assert resp.status_code == 200
    assert resp.json()["status"] == "stopped"


def test_api_scheduler_start_requires_admin() -> None:
    """POST /scheduler/start requires admin role."""
    os.environ["FPA_API_KEYS"] = "analystkey:analyst"
    from src.auth import load_keys

    load_keys()
    client = _make_client()
    resp = client.post("/scheduler/start", headers={"X-API-Key": "analystkey"})
    assert resp.status_code == 403


def test_api_scheduler_stop_requires_admin() -> None:
    """POST /scheduler/stop requires admin role."""
    os.environ["FPA_API_KEYS"] = "analystkey:analyst"
    from src.auth import load_keys

    load_keys()
    client = _make_client()
    resp = client.post("/scheduler/stop", headers={"X-API-Key": "analystkey"})
    assert resp.status_code == 403


# ---------------------------------------------------------------------------
# Dashboard helpers
# ---------------------------------------------------------------------------
def test_dashboard_get_scheduler_status() -> None:
    """Dashboard helper returns scheduler status."""
    from src.utils.dashboard_helpers import get_scheduler_status as dash_status

    status = dash_status()
    assert "running" in status


def test_dashboard_scheduler_status_import_error() -> None:
    """Dashboard helper handles import failure gracefully."""
    with patch.dict("sys.modules", {"src.scheduler_app": None}):
        from src.utils.dashboard_helpers import get_scheduler_status

        status = get_scheduler_status()
        assert status["running"] is False
        assert "error" in status
