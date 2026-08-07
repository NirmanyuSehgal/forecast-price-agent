from __future__ import annotations

from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse


class AppError(Exception):
    """Structured application error with code + message + optional details."""

    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 400,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details

    def to_dict(self) -> dict[str, Any]:
        body: dict[str, Any] = {
            "error": {
                "code": self.code,
                "message": self.message,
            }
        }
        if self.details:
            body["error"]["details"] = self.details
        return body


class RunNotFoundError(AppError):
    def __init__(self, run_id: str) -> None:
        super().__init__(
            code="RUN_NOT_FOUND",
            message=f"Run '{run_id}' not found.",
            status_code=404,
            details={"run_id": run_id},
        )


class DomainNotFoundError(AppError):
    def __init__(self, domain: str) -> None:
        super().__init__(
            code="DOMAIN_NOT_FOUND",
            message=f"Domain config '{domain}' not found.",
            status_code=422,
            details={"domain": domain},
        )


class RunNotAwaitingApprovalError(AppError):
    def __init__(self, run_id: str, status: str) -> None:
        super().__init__(
            code="RUN_NOT_AWAITING_APPROVAL",
            message=f"Run '{run_id}' is not awaiting approval (status={status}).",
            status_code=409,
            details={"run_id": run_id, "current_status": status},
        )


class RunAlreadyExistsError(AppError):
    def __init__(self, run_id: str) -> None:
        super().__init__(
            code="RUN_ALREADY_EXISTS",
            message=f"Run '{run_id}' already exists.",
            status_code=409,
            details={"run_id": run_id},
        )


class PipelineError(AppError):
    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(
            code="PIPELINE_FAILED",
            message=message,
            status_code=500,
            details=details,
        )


async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    """Global exception handler for AppError."""
    return JSONResponse(status_code=exc.status_code, content=exc.to_dict())
