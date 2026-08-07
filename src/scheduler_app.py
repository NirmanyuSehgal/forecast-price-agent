from __future__ import annotations

import threading
from datetime import datetime, timezone
from typing import Any

from . import service
from .config_loader import load_settings
from .utils.logging import get_logger

logger = get_logger("scheduler")

_settings = load_settings()
_scheduler: Any | None = None
_lock = threading.Lock()
_started_at: str | None = None


def _run_job(domain: str | None = None) -> None:
    try:
        run_id = service.start_run(domain=domain)
        logger.info("scheduled_run_started", run_id=run_id)
    except Exception as exc:  # noqa: BLE001
        logger.error("scheduled_run_failed", error=str(exc))


def start_scheduler() -> Any:
    """Start a scheduled pipeline run per settings.scheduler config.

    Supports both ``cron`` strings (e.g. ``"0 2 * * *"``) and legacy
    ``hour``/``minute`` integers.
    """
    global _scheduler, _started_at
    with _lock:
        if _scheduler is not None:
            return _scheduler
        from apscheduler.schedulers.background import BackgroundScheduler
        from apscheduler.triggers.cron import CronTrigger

        sched = _settings.scheduler
        domain = sched.get("domain")
        cron_str = sched.get("cron")

        if cron_str:
            trigger = CronTrigger.from_crontab(cron_str)
            logger.info("scheduler_started", cron=cron_str)
        else:
            hour = int(sched.get("hour", 2))
            minute = int(sched.get("minute", 0))
            trigger = CronTrigger(hour=hour, minute=minute)
            logger.info("scheduler_started", hour=hour, minute=minute)

        _scheduler = BackgroundScheduler()
        _scheduler.add_job(
            _run_job,
            trigger=trigger,
            id="daily_pipeline",
            kwargs={"domain": domain},
        )
        _scheduler.start()
        _started_at = datetime.now(timezone.utc).isoformat()
        return _scheduler


def shutdown_scheduler() -> None:
    global _scheduler, _started_at
    with _lock:
        if _scheduler is not None:
            _scheduler.shutdown(wait=False)
            _scheduler = None
            _started_at = None


def get_scheduler_status() -> dict[str, Any]:
    """Return current scheduler status and job info."""
    sched = _settings.scheduler
    cron_str = sched.get("cron", "0 2 * * *")
    enabled_cfg = sched.get("enabled", False)

    if _scheduler is None:
        return {
            "running": False,
            "enabled_config": enabled_cfg,
            "cron": cron_str,
            "domain": sched.get("domain"),
            "started_at": None,
            "next_run": None,
            "jobs": [],
        }

    jobs: list[dict[str, Any]] = []
    next_run_str: str | None = None
    for job in _scheduler.get_jobs():
        job_info: dict[str, Any] = {
            "id": job.id,
            "name": job.name,
            "next_run_time": str(job.next_run_time) if job.next_run_time else None,
        }
        jobs.append(job_info)
        if job.next_run_time and next_run_str is None:
            next_run_str = job.next_run_time.isoformat()

    return {
        "running": True,
        "enabled_config": enabled_cfg,
        "cron": cron_str,
        "domain": sched.get("domain"),
        "started_at": _started_at,
        "next_run": next_run_str,
        "jobs": jobs,
    }
