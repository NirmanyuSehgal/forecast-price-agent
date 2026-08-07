from __future__ import annotations

import hashlib
import os
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any

import bcrypt
from fastapi import HTTPException, Request

from .config_loader import load_settings
from .utils.logging import get_logger

logger = get_logger("auth")


class Role(str, Enum):
    ADMIN = "admin"
    ANALYST = "analyst"
    APPROVER = "approver"
    VIEWER = "viewer"


# Maps each role to the set of roles it can substitute for (itself + children).
_ROLE_HIERARCHY: dict[Role, set[Role]] = {
    Role.ADMIN: {Role.ADMIN, Role.ANALYST, Role.APPROVER, Role.VIEWER},
    Role.ANALYST: {Role.ANALYST, Role.VIEWER},
    Role.APPROVER: {Role.APPROVER, Role.VIEWER},
    Role.VIEWER: {Role.VIEWER},
}


@dataclass
class AuthContext:
    """Resolved identity for a request.

    ``merchant_id`` is ``None`` for platform-level/system keys (e.g. the
    operator's FPA_API_KEYS). Merchant-scoped keys always carry a merchant_id.
    """

    merchant_id: str | None
    role: Role
    key_hash: str | None = None


# Platform-level key store, populated from env var FPA_API_KEYS on startup.
# Format: ``FPA_API_KEYS="key1:admin,key2:analyst,key3:viewer"``.
# These keys act as the platform operator (merchant_id = None).
_system_store: dict[str, Role] = {}


def is_production() -> bool:
    """True when ``FPA_ENV`` is ``production``/``prod``."""
    return os.environ.get("FPA_ENV", "").strip().lower() in {"production", "prod"}


def dev_endpoints_enabled() -> bool:
    """Whether dev/test endpoints (e.g. ``/auth/dev-key``) are available.

    Explicitly controlled via ``FPA_ENABLE_DEV_ENDPOINTS``; defaults to enabled
    in development and disabled in production.
    """
    flag = os.environ.get("FPA_ENABLE_DEV_ENDPOINTS")
    if flag is not None and flag.strip():
        return flag.strip().lower() in {"1", "true", "yes", "on"}
    return not is_production()


def _hash_key(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def load_keys() -> None:
    """Load platform API keys from ``FPA_API_KEYS`` env var.

    Format: ``key1:admin,key2:analyst,key3:viewer``
    If the env var is empty or missing, a dev-only admin key is generated —
    unless ``FPA_ENV=production``, in which case startup fails fast.
    """
    global _system_store
    raw = os.environ.get("FPA_API_KEYS", "")
    store: dict[str, Role] = {}
    for pair in raw.split(","):
        pair = pair.strip()
        if not pair:
            continue
        parts = pair.split(":")
        if len(parts) == 2:
            key, role_str = parts[0].strip(), parts[1].strip()
            try:
                role = Role(role_str)
            except ValueError:
                logger.warning("invalid_role", key_prefix=key[:8], role=role_str)
                continue
            store[_hash_key(key)] = role

    if not store:
        if is_production():
            raise RuntimeError(
                "FPA_API_KEYS must be set when FPA_ENV=production. "
                "Provide at least one 'key:role' pair (roles: admin, analyst, "
                "approver, viewer)."
            )
        dev_key = secrets.token_urlsafe(32)
        store[_hash_key(dev_key)] = Role.ADMIN
        logger.warning(
            "dev_api_key_generated",
            key=dev_key,
            message="Set FPA_API_KEYS env var for production.",
        )

    _system_store = store


def get_key_store() -> dict[str, Role]:
    return _system_store


def _db() -> Any:
    from .utils.persistence import get_db

    return get_db()


def register_api_key(merchant_id: str, role: Role, label: str | None = None) -> str:
    """Create a per-merchant API key, stored hashed in the database.

    Returns the raw key — show it to the caller once.
    """
    from .utils.persistence import init_db

    init_db()
    key = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc).isoformat()
    _db().put_api_key(_hash_key(key), merchant_id, role.value, label, now)
    return key


def revoke_api_key(key_hash: str) -> None:
    """Revoke a merchant API key by its hash."""
    from .utils.persistence import init_db

    init_db()
    _db().revoke_api_key(key_hash, datetime.now(timezone.utc).isoformat())


# ---------------------------------------------------------------------------
# Merchant accounts (Phase B)
# ---------------------------------------------------------------------------

_BCRYPT_ROUNDS = 12


def hash_password(password: str) -> str:
    """Hash a plaintext password with bcrypt (random salt embedded)."""
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=_BCRYPT_ROUNDS)).decode()


def verify_password(password: str, password_hash: str) -> bool:
    """Check a password against a stored bcrypt hash."""
    try:
        return bcrypt.checkpw(password.encode(), password_hash.encode())
    except ValueError:
        return False


def create_merchant(
    email: str,
    password: str,
    name: str | None = None,
) -> dict[str, Any]:
    """Register a new merchant account.

    Raises ``ValueError`` if the email is already registered.
    """
    now = datetime.now(timezone.utc).isoformat()
    merchant_id = uuid.uuid4().hex[:12]
    name = name or email.split("@")[0]
    try:
        _db().upsert_merchant(
            merchant_id=merchant_id,
            name=name,
            email=email,
            status="active",
            created_at=now,
            settings_json=None,
        )
    except Exception as exc:  # noqa: BLE001
        if "UNIQUE" in str(exc) or "duplicate" in str(exc):
            raise ValueError("email already registered") from None
        raise
    _db().set_merchant_password_hash(merchant_id, hash_password(password))
    return _db().get_merchant(merchant_id) or {}


def issue_verification(merchant_id: str) -> str:
    """Create a magic-link verification token (raw) for a merchant.

    The raw token is returned to be emailed; only its SHA-256 hash is stored.
    """
    raw = secrets.token_urlsafe(32)
    cfg = load_settings().auth
    ttl_hours = int(cfg.get("verification_ttl_hours", 24))
    now = datetime.now(timezone.utc)
    _db().put_verification(
        token_hash=_hash_key(raw),
        merchant_id=merchant_id,
        expires_at=(now + timedelta(hours=ttl_hours)).isoformat(),
        created_at=now.isoformat(),
    )
    return raw


def verification_ready(merchant_id: str) -> bool:
    """Enforce a resend cooldown: at most one link per ``cooldown_minutes``."""
    cfg = load_settings().email
    cooldown = int(cfg.get("resend_cooldown_minutes", 12))
    since = (datetime.now(timezone.utc) - timedelta(minutes=cooldown)).isoformat()
    return not _db().recent_verifications(merchant_id, since)


def consume_verification(raw_token: str) -> dict[str, Any] | None:
    """Validate + consume a magic-link token.

    Returns the merchant row if valid, otherwise ``None``.
    """
    row = _db().get_verification(_hash_key(raw_token))
    if row is None or row.get("used_at"):
        return None
    expires_at = row["expires_at"]
    try:
        if datetime.fromisoformat(expires_at) < datetime.now(timezone.utc):
            return None
    except ValueError:
        return None
    _db().mark_verification_used(row["token_hash"], datetime.now(timezone.utc).isoformat())
    _db().mark_merchant_verified(row["merchant_id"])
    return _db().get_merchant(row["merchant_id"])


def create_session(merchant_id: str, role: Role = Role.ADMIN) -> dict[str, Any]:
    """Create a session token for a merchant (tenant admin by default)."""
    cfg = load_settings().auth
    ttl_hours = int(cfg.get("session_ttl_hours", 72))
    raw = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(hours=ttl_hours)
    _db().put_session(
        token_hash=_hash_key(raw),
        merchant_id=merchant_id,
        role=role.value,
        expires_at=expires_at.isoformat(),
        created_at=now.isoformat(),
    )
    return {
        "token": raw,
        "merchant_id": merchant_id,
        "role": role.value,
        "expires_at": expires_at.isoformat(),
    }


def resolve_session_token(raw_token: str) -> AuthContext | None:
    """Resolve a session token to an :class:`AuthContext` if valid."""
    row = _db().get_session(_hash_key(raw_token))
    if row is None or row.get("revoked_at"):
        return None
    expires_at = row["expires_at"]
    try:
        if datetime.fromisoformat(expires_at) < datetime.now(timezone.utc):
            return None
    except ValueError:
        return None
    try:
        role = Role(row["role"])
    except ValueError:
        return None
    return AuthContext(
        merchant_id=row["merchant_id"], role=role, key_hash=f"session:{raw_token[:8]}"
    )


def revoke_session(raw_token: str) -> None:
    """Revoke a session token (logout)."""
    _db().revoke_session(_hash_key(raw_token), datetime.now(timezone.utc).isoformat())


def _resolve_auth(request: Request) -> AuthContext:
    """Authenticate the request and return the caller's auth context.

    Accepts either a ``X-API-Key`` header (platform or per-merchant API key) or
    an ``Authorization: Bearer <session-token>`` header (merchant UI session).
    Raises 401 if the credential is missing or invalid.
    """
    raw_key: str | None = request.headers.get("X-API-Key")

    if not raw_key:
        # Merchant UI sessions use Authorization: Bearer <token>.
        auth_header = request.headers.get("Authorization", "")
        if auth_header.lower().startswith("bearer "):
            session_token = auth_header[7:].strip()
            ctx = resolve_session_token(session_token)
            if ctx is not None:
                return ctx
        raise HTTPException(
            status_code=401,
            detail={
                "error": {
                    "code": "MISSING_API_KEY",
                    "message": "X-API-Key header or Authorization Bearer token is required.",
                }
            },
        )

    key_hash = _hash_key(raw_key)

    # 1) Platform-level keys (operator, merchant_id = None).
    role = _system_store.get(key_hash)
    if role is not None:
        return AuthContext(merchant_id=None, role=role, key_hash=key_hash)

    # 2) Per-merchant keys from the database.
    try:
        row = _db().get_api_key_owner(key_hash)
    except Exception:  # noqa: BLE001
        row = None
    if row is not None and row.get("revoked_at") is None:
        try:
            return AuthContext(
                merchant_id=row["merchant_id"],
                role=Role(row["role"]),
                key_hash=key_hash,
            )
        except ValueError:
            pass

    raise HTTPException(
        status_code=401,
        detail={
            "error": {
                "code": "INVALID_API_KEY",
                "message": "The provided API key is invalid.",
            }
        },
    )


def require_role(required: Role):
    """FastAPI dependency that enforces a minimum role for the caller.

    Returns the resolved :class:`AuthContext` and sets
    ``request.state.auth`` for downstream scoping.
    """

    def _dep(request: Request) -> AuthContext:
        ctx = _resolve_auth(request)
        allowed = _ROLE_HIERARCHY.get(ctx.role, set())
        if required not in allowed:
            raise HTTPException(
                status_code=403,
                detail={
                    "error": {
                        "code": "INSUFFICIENT_ROLE",
                        "message": f"Role '{required.value}' is required. "
                        f"Your role: '{ctx.role.value}'.",
                    }
                },
            )
        request.state.auth = ctx
        return ctx

    return _dep


def authenticate(request: Request) -> AuthContext:
    """FastAPI dependency: validate API key, return AuthContext (any valid role)."""
    ctx = _resolve_auth(request)
    request.state.auth = ctx
    return ctx


def create_test_key(role: Role = Role.ADMIN) -> str:
    """Generate a random platform-level API key with the given role."""
    key = secrets.token_urlsafe(32)
    _system_store[_hash_key(key)] = role
    return key
