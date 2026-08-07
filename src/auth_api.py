from __future__ import annotations

import hashlib
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote

import httpx
import jwt as pyjwt
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, EmailStr

from .auth import (
    _ROLE_HIERARCHY,
    AuthContext,
    Role,
    authenticate,
    consume_verification,
    create_merchant,
    create_session,
    issue_verification,
    register_api_key,
    revoke_session,
    verification_ready,
    verify_password,
)
from .config_loader import load_settings
from .email_client import get_email_client
from .ratelimit import limiter
from .utils.crypto import encrypt_secret
from .utils.logging import get_logger
from .utils.persistence import get_db

logger = get_logger("auth_api")

router = APIRouter(prefix="/auth", tags=["auth"])

_GOOGLE_CERTS_URL = "https://www.googleapis.com/oauth2/v3/certs"
_SHOP_RE = re.compile(r"^[a-z0-9][a-z0-9-]*\.myshopify\.com$")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _cfg() -> dict[str, Any]:
    return load_settings().auth


def _email_cfg() -> dict[str, Any]:
    return load_settings().email


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------
class RegisterRequest(BaseModel):
    email: EmailStr
    password: str
    name: str | None = None


class VerifyRequest(BaseModel):
    token: str


class ResendRequest(BaseModel):
    email: EmailStr


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class GoogleTokenRequest(BaseModel):
    id_token: str


class ShopifyInstallRequest(BaseModel):
    shop: str


class ShopifyUninstallRequest(BaseModel):
    myshopify_domain: str | None = None
    domain: str | None = None


class ApiKeyCreateRequest(BaseModel):
    label: str | None = None
    role: str | None = None


def _session_response(merchant: dict[str, Any]) -> dict[str, Any]:
    session = create_session(merchant["merchant_id"])
    return {
        "token": session["token"],
        "merchant_id": merchant["merchant_id"],
        "role": session["role"],
        "expires_at": session["expires_at"],
        "email": merchant["email"],
        "email_verified": bool(merchant.get("email_verified")),
    }


# ---------------------------------------------------------------------------
# Registration / verification
# ---------------------------------------------------------------------------
@router.post("/register", status_code=201)
@limiter.limit("5/minute")
def register(
    request: Request,
    body: RegisterRequest,
) -> dict[str, Any]:
    """Register a new merchant account and email a magic-link verification."""
    email = body.email.lower()
    if len(body.password) < 8:
        raise HTTPException(
            status_code=422,
            detail={
                "error": {
                    "code": "WEAK_PASSWORD",
                    "message": "Password must be at least 8 characters.",
                }
            },
        )
    try:
        merchant = create_merchant(email, body.password, body.name)
    except ValueError:
        raise HTTPException(
            status_code=409,
            detail={
                "error": {
                    "code": "EMAIL_ALREADY_REGISTERED",
                    "message": "An account with this email already exists.",
                }
            },
        ) from None
    raw = issue_verification(merchant["merchant_id"])
    client = get_email_client()
    client.send_verification(email, client.verification_url(raw))
    logger.info("merchant_registered", merchant_id=merchant["merchant_id"])
    return {
        "merchant_id": merchant["merchant_id"],
        "email": email,
        "email_verified": False,
        "message": "Verification email sent.",
    }


@router.post("/verify")
@limiter.limit("20/minute")
def verify(
    request: Request,
    body: VerifyRequest,
) -> dict[str, Any]:
    """Consume a magic-link token, verify the merchant, and issue a session."""
    merchant = consume_verification(body.token)
    if merchant is None:
        raise HTTPException(
            status_code=400,
            detail={
                "error": {
                    "code": "INVALID_VERIFICATION_TOKEN",
                    "message": "The verification link is invalid or expired.",
                }
            },
        )
    return _session_response(merchant)


@router.post("/resend")
@limiter.limit("5/hour")
def resend(
    request: Request,
    body: ResendRequest,
) -> dict[str, Any]:
    """Resend the verification email (cooldown-limited per merchant)."""
    email = body.email.lower()
    merchant = get_db().get_merchant_by_email(email)
    sent = False
    if merchant is not None and not merchant.get("email_verified"):
        merchant_id = merchant["merchant_id"]
        if verification_ready(merchant_id):
            raw = issue_verification(merchant_id)
            client = get_email_client()
            client.send_verification(email, client.verification_url(raw))
            sent = True
    # Always 200: don't reveal whether the email is registered.
    return {"message": "If an account exists, a verification email is on its way.", "sent": sent}


# ---------------------------------------------------------------------------
# Login / session
# ---------------------------------------------------------------------------
@router.post("/login")
@limiter.limit("10/minute")
def login(
    request: Request,
    body: LoginRequest,
) -> dict[str, Any]:
    """Log in with email + password, returning a session token."""
    email = body.email.lower()
    merchant = get_db().get_merchant_by_email(email)
    if merchant is None or not merchant.get("password_hash"):
        raise HTTPException(
            status_code=401,
            detail={
                "error": {
                    "code": "INVALID_CREDENTIALS",
                    "message": "Email or password is incorrect.",
                }
            },
        )
    if not verify_password(body.password, merchant["password_hash"]):
        raise HTTPException(
            status_code=401,
            detail={
                "error": {
                    "code": "INVALID_CREDENTIALS",
                    "message": "Email or password is incorrect.",
                }
            },
        )
    if not merchant.get("email_verified"):
        raise HTTPException(
            status_code=403,
            detail={
                "error": {
                    "code": "EMAIL_NOT_VERIFIED",
                    "message": "Verify your email before logging in.",
                }
            },
        )
    logger.info("merchant_login", merchant_id=merchant["merchant_id"])
    return _session_response(merchant)


@router.post("/logout")
@limiter.limit("20/minute")
def logout(
    request: Request,
    _auth: AuthContext = Depends(authenticate),
) -> dict[str, str]:
    """Revoke the current session token (requires a Bearer session)."""
    auth_header = request.headers.get("Authorization", "")
    if auth_header.lower().startswith("bearer "):
        revoke_session(auth_header[7:].strip())
    return {"status": "logged_out"}


@router.get("/me")
@limiter.limit("100/minute")
def me(
    request: Request,
    _auth: AuthContext = Depends(authenticate),
) -> dict[str, Any]:
    """Return the current caller's identity/profile."""
    if _auth.merchant_id is None:
        return {
            "merchant_id": None,
            "role": _auth.role.value,
            "platform": True,
        }
    merchant = get_db().get_merchant(_auth.merchant_id) or {}
    return {
        "merchant_id": merchant.get("merchant_id"),
        "email": merchant.get("email"),
        "name": merchant.get("name"),
        "status": merchant.get("status"),
        "email_verified": bool(merchant.get("email_verified")),
        "role": _auth.role.value,
        "platform": False,
    }


# ---------------------------------------------------------------------------
# Google OAuth
# ---------------------------------------------------------------------------
def _fetch_google_certs() -> dict[str, dict[str, Any]]:
    resp = httpx.get(_GOOGLE_CERTS_URL, timeout=15)
    resp.raise_for_status()
    return {key["kid"]: key for key in resp.json()["keys"]}


def _verify_google_id_token(id_token: str) -> dict[str, Any]:
    """Verify a Google-signed id_token and return its claims."""
    cfg = _cfg()
    client_id = os.environ.get("FPA_GOOGLE_CLIENT_ID", cfg.get("google_client_id", ""))
    if not client_id:
        raise HTTPException(
            status_code=503,
            detail={
                "error": {
                    "code": "GOOGLE_NOT_CONFIGURED",
                    "message": "Google sign-in is not configured.",
                }
            },
        )
    try:
        header = pyjwt.get_unverified_header(id_token)
        certs = _fetch_google_certs()
        key: Any = certs[header["kid"]]
        return pyjwt.decode(
            id_token,
            key,
            algorithms=["RS256"],
            audience=client_id,
            issuer=["accounts.google.com", "https://accounts.google.com"],
        )
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=401,
            detail={
                "error": {
                    "code": "INVALID_GOOGLE_TOKEN",
                    "message": "The Google token could not be verified.",
                }
            },
        ) from exc


@router.post("/google/token")
@limiter.limit("10/minute")
def google_token(
    request: Request,
    body: GoogleTokenRequest,
) -> dict[str, Any]:
    """Exchange a Google id_token for a platform session (auto-verified)."""
    claims = _verify_google_id_token(body.id_token)
    email = claims.get("email", "").lower()
    if not email or not claims.get("email_verified"):
        raise HTTPException(
            status_code=400,
            detail={
                "error": {
                    "code": "GOOGLE_EMAIL_UNVERIFIED",
                    "message": "Google did not verify this email address.",
                }
            },
        )
    merchant = get_db().get_merchant_by_email(email)
    if merchant is None:
        # Auto-register a verified account (random, unrecoverable password).
        merchant = create_merchant(email, secrets.token_urlsafe(24), claims.get("name"))
        merchant["name"] = claims.get("name")
    if not merchant.get("email_verified"):
        get_db().mark_merchant_verified(merchant["merchant_id"])
        merchant["email_verified"] = True
    logger.info("google_login", merchant_id=merchant["merchant_id"])
    return _session_response(merchant)


# ---------------------------------------------------------------------------
# Shopify OAuth
# ---------------------------------------------------------------------------
def _normalize_shop(shop: str) -> str:
    shop = shop.strip().lower()
    if shop.startswith("http://"):
        shop = shop[7:]
    if shop.startswith("https://"):
        shop = shop[8:]
    if "/" in shop:
        shop = shop.split("/")[0]
    if not shop.endswith(".myshopify.com") and "." not in shop:
        shop = f"{shop}.myshopify.com"
    if not _SHOP_RE.match(shop):
        raise HTTPException(
            status_code=422,
            detail={
                "error": {
                    "code": "INVALID_SHOP",
                    "message": "Shop must be a valid myshopify.com domain.",
                }
            },
        )
    return shop


@router.post("/shopify/install")
@limiter.limit("10/minute")
def shopify_install(
    request: Request,
    body: ShopifyInstallRequest,
    _auth: AuthContext = Depends(authenticate),
) -> dict[str, Any]:
    """Create a Shopify OAuth authorization URL bound to the caller's merchant."""
    if _auth.merchant_id is None:
        raise HTTPException(
            status_code=400,
            detail={
                "error": {
                    "code": "MERCHANT_REQUIRED",
                    "message": "A merchant session is required to install a store.",
                }
            },
        )
    cfg = _cfg()
    client_id = os.environ.get("FPA_SHOPIFY_CLIENT_ID", cfg.get("shopify_client_id", ""))
    if not client_id:
        raise HTTPException(
            status_code=503,
            detail={
                "error": {
                    "code": "SHOPIFY_NOT_CONFIGURED",
                    "message": "Shopify integration is not configured.",
                }
            },
        )
    shop = _normalize_shop(body.shop)
    scopes = cfg.get("shopify_scopes", "read_products,write_products,read_orders,read_inventory")
    state = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    get_db().put_oauth_state(
        state=state,
        merchant_id=_auth.merchant_id,
        platform="shopify",
        shop=shop,
        scope=scopes,
        expires_at=(now + timedelta(minutes=10)).isoformat(),
        created_at=now.isoformat(),
    )
    callback = _shopify_callback_url()
    redirect_url = (
        f"https://{shop}/admin/oauth/authorize"
        f"?client_id={client_id}"
        f"&scope={quote(scopes)}"
        f"&redirect_uri={quote(callback, safe='')}"
        f"&state={state}"
    )
    return {"redirect_url": redirect_url, "state": state}


def _shopify_callback_url() -> str:
    cfg = _cfg()
    base = os.environ.get("FPA_BASE_URL", _email_cfg().get("base_url", "http://localhost:8000"))
    path = cfg.get("shopify_callback_path", "/auth/shopify/callback")
    if not path.startswith("/"):
        path = f"/{path}"
    return f"{base.rstrip('/')}{path}"


def _exchange_shopify_code(shop: str, code: str) -> str:
    """Exchange an authorization code for a Shopify access token."""
    cfg = _cfg()
    client_id = os.environ.get("FPA_SHOPIFY_CLIENT_ID", cfg.get("shopify_client_id", ""))
    client_secret = os.environ.get(
        "FPA_SHOPIFY_CLIENT_SECRET", cfg.get("shopify_client_secret", "")
    )
    resp = httpx.post(
        f"https://{shop}/admin/oauth/access_token",
        json={"client_id": client_id, "client_secret": client_secret, "code": code},
        timeout=20,
    )
    if resp.status_code >= 400:
        logger.warning("shopify_token_exchange_failed", shop=shop, status=resp.status_code)
        raise HTTPException(
            status_code=502,
            detail={
                "error": {
                    "code": "SHOPIFY_TOKEN_FAILED",
                    "message": "Shopify rejected the authorization code.",
                }
            },
        )
    return resp.json()["access_token"]


@router.get("/shopify/callback")
@limiter.limit("20/minute")
def shopify_callback(
    request: Request,
    code: str,
    state: str,
    shop: str,
) -> Any:
    """Shopify OAuth callback: validate state, exchange code, store the store."""
    oauth = get_db().get_oauth_state(state)
    if (
        oauth is None
        or oauth.get("used_at")
        or oauth.get("platform") != "shopify"
        or oauth.get("shop") != _normalize_shop(shop)
    ):
        raise HTTPException(
            status_code=400,
            detail={
                "error": {
                    "code": "INVALID_OAUTH_STATE",
                    "message": "The OAuth state is invalid or expired.",
                }
            },
        )
    try:
        expires_at = datetime.fromisoformat(oauth["expires_at"])
        if expires_at < datetime.now(timezone.utc):
            raise ValueError("expired")
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail={
                "error": {
                    "code": "INVALID_OAUTH_STATE",
                    "message": "The OAuth state is invalid or expired.",
                }
            },
        ) from None
    merchant_id = oauth["merchant_id"]
    get_db().mark_oauth_state_used(state, _now())

    access_token = _exchange_shopify_code(_normalize_shop(shop), code)
    encrypted = encrypt_secret(access_token)
    normalized_shop = _normalize_shop(shop)
    get_db().upsert_store(
        store_id=normalized_shop,
        merchant_id=merchant_id,
        platform="shopify",
        name=normalized_shop,
        access_token_enc=encrypted,
        config_json='{"scope":"' + (oauth.get("scope") or "") + '"}',
        is_active=True,
        connected_at=_now(),
    )
    logger.info("shopify_connected", shop=normalized_shop, merchant_id=merchant_id)

    frontend_origin = os.environ.get("FPA_FRONTEND_ORIGIN", _cfg().get("frontend_origin", ""))
    if frontend_origin:
        return RedirectResponse(
            url=f"{frontend_origin.rstrip('/')}/settings?shop={quote(normalized_shop)}&connected=1"
        )
    return {"status": "connected", "shop": normalized_shop}


@router.get("/shopify/config")
@limiter.limit("60/minute")
def shopify_config(request: Request) -> dict[str, Any]:
    """Return Shopify app configuration for the frontend."""
    cfg = _cfg()
    client_id = os.environ.get("FPA_SHOPIFY_CLIENT_ID", cfg.get("shopify_client_id", ""))
    return {
        "client_id": client_id,
        "scopes": cfg.get("shopify_scopes", ""),
        "callback_url": _shopify_callback_url(),
    }


@router.post("/shopify/uninstall")
@limiter.limit("60/minute")
def shopify_uninstall(
    request: Request,
    body: ShopifyUninstallRequest | None = None,
) -> dict[str, str]:
    """Webhook receiver: mark a store inactive on app uninstall."""
    shop = request.headers.get("X-Shopify-Shop-Domain") or request.query_params.get("shop") or ""
    if not shop and body is not None:
        shop = body.myshopify_domain or body.domain or ""
    shop = shop.strip().lower()
    if shop:
        existing = get_db().get_store(shop)
        if existing is None:
            logger.info("shopify_uninstall_unknown_shop", shop=shop)
            return {"status": "ok"}
        get_db().upsert_store(
            store_id=shop,
            merchant_id=existing["merchant_id"],
            platform="shopify",
            name=existing.get("name") or shop,
            access_token_enc=existing.get("access_token_enc"),
            is_active=False,
        )
        logger.info("shopify_uninstalled", shop=shop)
    return {"status": "ok"}


# ---------------------------------------------------------------------------
# Per-merchant API keys
# ---------------------------------------------------------------------------
_ALLOWED_API_KEY_ROLES = {Role.VIEWER, Role.ANALYST, Role.APPROVER}


@router.post("/api-keys", status_code=201)
@limiter.limit("10/minute")
def create_merchant_api_key(
    request: Request,
    body: ApiKeyCreateRequest,
    _auth: AuthContext = Depends(authenticate),
) -> dict[str, Any]:
    """Create a per-merchant API key (role <= caller's role)."""
    if _auth.merchant_id is None:
        raise HTTPException(
            status_code=400,
            detail={
                "error": {"code": "MERCHANT_REQUIRED", "message": "A merchant session is required."}
            },
        )
    role = Role(body.role) if body.role else Role.ANALYST
    if role not in _ALLOWED_API_KEY_ROLES:
        raise HTTPException(
            status_code=422,
            detail={
                "error": {
                    "code": "INVALID_API_KEY_ROLE",
                    "message": "Role must be one of: viewer, analyst, approver.",
                }
            },
        )
    if role not in _ROLE_HIERARCHY.get(_auth.role, set()):
        raise HTTPException(
            status_code=403,
            detail={
                "error": {
                    "code": "INSUFFICIENT_ROLE",
                    "message": "You cannot create a key with this role.",
                }
            },
        )
    raw = register_api_key(_auth.merchant_id, role, body.label)
    key_hash = hashlib.sha256(raw.encode()).hexdigest()
    return {"api_key": raw, "key_hash": key_hash, "role": role.value, "label": body.label}


@router.get("/api-keys")
@limiter.limit("100/minute")
def list_merchant_api_keys(
    request: Request,
    _auth: AuthContext = Depends(authenticate),
) -> list[dict[str, Any]]:
    """List the caller's API keys (metadata only; raw keys are not stored)."""
    if _auth.merchant_id is None:
        raise HTTPException(
            status_code=400,
            detail={
                "error": {"code": "MERCHANT_REQUIRED", "message": "A merchant session is required."}
            },
        )
    return get_db().list_api_keys(merchant_id=_auth.merchant_id)


@router.delete("/api-keys/{key_hash}")
@limiter.limit("20/minute")
def revoke_merchant_api_key(
    request: Request,
    key_hash: str,
    _auth: AuthContext = Depends(authenticate),
) -> dict[str, str]:
    """Revoke one of the caller's API keys."""
    if _auth.merchant_id is None:
        raise HTTPException(
            status_code=400,
            detail={
                "error": {"code": "MERCHANT_REQUIRED", "message": "A merchant session is required."}
            },
        )
    row = get_db().get_api_key_owner(key_hash)
    if row is None or row.get("merchant_id") != _auth.merchant_id:
        raise HTTPException(
            status_code=404,
            detail={"error": {"code": "API_KEY_NOT_FOUND", "message": "API key not found."}},
        )
    get_db().revoke_api_key(key_hash, _now())
    return {"status": "revoked"}
