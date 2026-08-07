from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from .auth import AuthContext, authenticate
from .auth_api import _normalize_shop
from .config_loader import load_connector_config, load_domain_config
from .ratelimit import limiter
from .utils.crypto import encrypt_secret
from .utils.persistence import get_db

router = APIRouter(prefix="/merchants", tags=["merchants"])

_SUPPORTED_PLATFORMS = ("shopify", "rest", "sql", "csv")


class StoreCreateRequest(BaseModel):
    name: str
    platform: str
    store_id: str | None = None
    token: str | None = None
    config: dict[str, Any] = Field(default_factory=dict)
    is_active: bool = True


def _require_merchant(_auth: AuthContext) -> str:
    if _auth.merchant_id is None:
        raise HTTPException(
            status_code=400,
            detail={
                "error": {"code": "MERCHANT_REQUIRED", "message": "A merchant session is required."}
            },
        )
    return _auth.merchant_id


def _owned_store(merchant_id: str, store_id: str) -> dict[str, Any]:
    store = get_db().get_store(store_id)
    if store is None or store.get("merchant_id") != merchant_id:
        raise HTTPException(
            status_code=404,
            detail={
                "error": {"code": "STORE_NOT_FOUND", "message": f"Store '{store_id}' not found."}
            },
        )
    return store


@router.get("/me")
@limiter.limit("100/minute")
def merchant_profile(
    request: Request,
    _auth: AuthContext = Depends(authenticate),
) -> dict[str, Any]:
    """Return the caller's merchant profile plus connected stores."""
    merchant_id = _require_merchant(_auth)
    merchant = get_db().get_merchant(merchant_id) or {}
    return {
        "merchant_id": merchant_id,
        "email": merchant.get("email"),
        "name": merchant.get("name"),
        "status": merchant.get("status"),
        "email_verified": bool(merchant.get("email_verified")),
        "settings": merchant.get("settings_json"),
        "stores": get_db().list_stores(merchant_id=merchant_id),
        "role": _auth.role.value,
    }


@router.get("/me/stores")
@limiter.limit("100/minute")
def merchant_stores(
    request: Request,
    _auth: AuthContext = Depends(authenticate),
) -> list[dict[str, Any]]:
    """List the caller's connected stores."""
    merchant_id = _require_merchant(_auth)
    return get_db().list_stores(merchant_id=merchant_id)


@router.post("/me/stores", status_code=201)
@limiter.limit("20/minute")
def create_store(
    request: Request,
    body: StoreCreateRequest,
    _auth: AuthContext = Depends(authenticate),
) -> dict[str, Any]:
    """Connect a non-OAuth data store (rest / sql / csv) for the caller.

    ``token`` is encrypted at rest; ``config`` holds non-secret connection
    details (e.g. ``{"base_url": ...}`` or ``{"csv_path": ...}``). Shopify
    stores must be installed via the OAuth flow instead.
    """
    merchant_id = _require_merchant(_auth)
    platform = body.platform.strip().lower()
    if platform not in _SUPPORTED_PLATFORMS:
        raise HTTPException(
            status_code=422,
            detail={
                "error": {
                    "code": "UNSUPPORTED_PLATFORM",
                    "message": f"Platform must be one of {_SUPPORTED_PLATFORMS}.",
                }
            },
        )

    store_id = body.store_id
    if store_id:
        store_id = store_id.strip()
    if platform == "shopify":
        store_id = _normalize_shop(store_id or body.name)
    else:
        store_id = store_id or uuid.uuid4().hex[:12]
        if get_db().get_store(store_id) is not None:
            raise HTTPException(
                status_code=409,
                detail={
                    "error": {
                        "code": "STORE_EXISTS",
                        "message": f"Store '{store_id}' already exists.",
                    }
                },
            )

    access_token_enc = encrypt_secret(body.token) if body.token else None
    config_json = json.dumps(body.config) if body.config else None
    connected_at = datetime.now(timezone.utc).isoformat()
    get_db().upsert_store(
        store_id=store_id,
        merchant_id=merchant_id,
        platform=platform,
        name=body.name,
        access_token_enc=access_token_enc,
        config_json=config_json,
        is_active=body.is_active,
        connected_at=connected_at,
    )
    return {
        "store_id": store_id,
        "merchant_id": merchant_id,
        "platform": platform,
        "name": body.name,
        "is_active": body.is_active,
        "connected_at": connected_at,
    }


@router.get("/me/stores/{store_id}/health")
@limiter.limit("60/minute")
def store_health(
    request: Request,
    store_id: str,
    _auth: AuthContext = Depends(authenticate),
) -> dict[str, Any]:
    """Probe the connector for a store the caller owns (credentials resolved)."""
    merchant_id = _require_merchant(_auth)
    store = _owned_store(merchant_id, store_id)

    from .connectors import build_connector

    cfg = load_connector_config()
    platform = (store.get("platform") or "").lower()
    bound = [
        name
        for name, spec in cfg.sources.items()
        if spec.enabled and (spec.platform or "").lower() == platform
    ]
    if not bound:
        detail = f"No enabled connector source is bound to platform '{store.get('platform')}'."
        return {
            "status": "error",
            "store_id": store_id,
            "platform": store.get("platform"),
            "detail": detail,
        }
    try:
        conn = build_connector(cfg, load_domain_config(), store=store)
        health = conn.health()
    except Exception as exc:  # noqa: BLE001
        health = {"status": "error", "detail": str(exc)}
    return {
        "store_id": store_id,
        "platform": store.get("platform"),
        "name": store.get("name"),
        **health,
    }


@router.delete("/me/stores/{store_id}")
@limiter.limit("20/minute")
def delete_store(
    request: Request,
    store_id: str,
    _auth: AuthContext = Depends(authenticate),
) -> dict[str, str]:
    """Disconnect a store owned by the caller."""
    merchant_id = _require_merchant(_auth)
    _owned_store(merchant_id, store_id)
    get_db().delete_store(store_id)
    return {"status": "deleted"}
