from __future__ import annotations

import os

from .api import app
from .config_loader import load_settings
from .scheduler_app import start_scheduler
from .utils.logging import get_logger

logger = get_logger("main")


def _scheduler_enabled() -> bool:
    """Scheduler is on when ``ENABLE_SCHEDULER`` env is set; otherwise it
    falls back to ``settings.scheduler.enabled`` (default off)."""
    env = os.getenv("ENABLE_SCHEDULER")
    if env is not None:
        return env.strip().lower() == "true"
    return bool(load_settings().scheduler.get("enabled", False))


def main() -> None:
    host = os.getenv("API_HOST", "0.0.0.0")
    port = int(os.getenv("API_PORT", "8000"))
    workers = int(os.getenv("API_WORKERS", "1"))

    if _scheduler_enabled():
        if workers > 1:
            logger.warning(
                "scheduler_single_worker_required",
                workers=workers,
                message="The in-process scheduler requires a single worker "
                "(--workers 1) to avoid duplicate runs.",
            )
        start_scheduler()

    import uvicorn

    uvicorn.run(app, host=host, port=port, workers=workers)


if __name__ == "__main__":
    main()
