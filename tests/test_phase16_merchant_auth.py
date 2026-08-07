from __future__ import annotations

import base64
import os
from datetime import datetime, timedelta, timezone

import jwt as pyjwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from src import auth as auth_mod
from src import auth_api
from src.api import app
from src.auth import (
    Role,
    _system_store,
    create_merchant,
    create_session,
    issue_verification,
)
from src.email_client import EmailClient
from src.utils import persistence
from src.utils.crypto import decrypt_secret

os.environ["FPA_ENCRYPTION_KEY"] = base64.urlsafe_b64encode(os.urandom(32)).decode()

EMAIL = "merchant@example.com"
PASSWORD = "hunter22secret"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    _system_store.clear()
    yield
    _system_store.clear()


@pytest.fixture
def tenant_db(tmp_path):
    prev = persistence._db
    db = persistence.Database(
        db_path=str(tmp_path / "fpa.db"),
        data_dir=str(tmp_path / "data"),
    )
    persistence._db = db
    yield db
    persistence._db = prev


@pytest.fixture
def mailer(monkeypatch, tenant_db):
    client = EmailClient({"provider": "console", "base_url": "http://testserver"})
    monkeypatch.setattr(auth_api, "get_email_client", lambda: client)
    return client


@pytest.fixture
def client(tenant_db):
    return TestClient(app, raise_server_exceptions=False)


def _register(client: TestClient, email=EMAIL, password=PASSWORD, name="Merchant") -> int:
    return client.post("/auth/register", json={"email": email, "password": password, "name": name})


def _verify_token_from(mailer: EmailClient) -> str:
    msg = mailer.sent[-1]
    url = next(line for line in msg["text"].splitlines() if "token=" in line)
    return url.split("token=")[1].split()[0]


def _seed_merchant(db, email=EMAIL, verified=False, password=PASSWORD) -> str:
    merchant = create_merchant(email, password, "Merchant")
    mid = merchant["merchant_id"]
    if verified:
        db.mark_merchant_verified(mid)
    return mid


def _session_headers(merchant_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_session(merchant_id)['token']}"}


class TestRegistration:
    def test_register_creates_merchant_and_sends_email(self, tenant_db, mailer, client):
        resp = _register(client)
        assert resp.status_code == 201
        body = resp.json()
        assert body["email"] == EMAIL
        assert body["email_verified"] is False
        assert mailer.sent and "token=" in mailer.sent[0]["text"]
        merchant = tenant_db.get_merchant(body["merchant_id"])
        assert merchant["status"] == "active"
        assert merchant["password_hash"] is not None
        assert merchant["email_verified"] == 0

    def test_register_duplicate_email_409(self, tenant_db, mailer, client):
        _register(client)
        resp = _register(client)
        assert resp.status_code == 409
        assert resp.json()["detail"]["error"]["code"] == "EMAIL_ALREADY_REGISTERED"

    def test_register_weak_password_422(self, client):
        resp = _register(client, password="short")
        assert resp.status_code == 422
        assert resp.json()["detail"]["error"]["code"] == "WEAK_PASSWORD"


class TestVerification:
    def test_verify_token_creates_session(self, tenant_db, mailer, client):
        _register(client)
        token = _verify_token_from(mailer)
        resp = client.post("/auth/verify", json={"token": token})
        assert resp.status_code == 200
        body = resp.json()
        assert body["email_verified"] is True
        assert body["token"]
        assert tenant_db.get_merchant(body["merchant_id"])["email_verified"] == 1

    def test_verify_invalid_token_400(self, client):
        resp = client.post("/auth/verify", json={"token": "garbage"})
        assert resp.status_code == 400
        assert resp.json()["detail"]["error"]["code"] == "INVALID_VERIFICATION_TOKEN"

    def test_verify_token_single_use(self, tenant_db, client):
        mid = _seed_merchant(tenant_db)
        raw = issue_verification(mid)
        assert client.post("/auth/verify", json={"token": raw}).status_code == 200
        resp = client.post("/auth/verify", json={"token": raw})
        assert resp.status_code == 400

    def test_verify_expired_token_rejected(self, tenant_db, client):
        mid = _seed_merchant(tenant_db)
        raw = issue_verification(mid)
        # Backdate the verification so it is expired.
        old = (datetime.now(timezone.utc) - timedelta(hours=48)).isoformat()
        tenant_db._conn().execute(
            "UPDATE email_verifications SET expires_at = ? WHERE merchant_id = ?",
            (old, mid),
        )
        tenant_db._conn().commit()
        resp = client.post("/auth/verify", json={"token": raw})
        assert resp.status_code == 400


class TestResend:
    def test_resend_sends_new_link_after_cooldown(self, tenant_db, mailer, client):
        mid = _seed_merchant(tenant_db)
        issue_verification(mid)
        # First resend is within the cooldown window -> suppressed.
        resp1 = client.post("/auth/resend", json={"email": EMAIL})
        assert resp1.status_code == 200
        assert resp1.json()["sent"] is False
        n_before = len(mailer.sent)
        # Force the cooldown window open by clearing old verification rows.
        tenant_db._conn().execute("DELETE FROM email_verifications")
        tenant_db._conn().commit()
        resp2 = client.post("/auth/resend", json={"email": EMAIL})
        assert resp2.status_code == 200
        assert resp2.json()["sent"] is True
        assert len(mailer.sent) == n_before + 1

    def test_resend_unknown_email_does_not_leak(self, client):
        resp = client.post("/auth/resend", json={"email": "nobody@example.com"})
        assert resp.status_code == 200
        assert resp.json()["sent"] is False


class TestLogin:
    def test_login_before_verify_403(self, tenant_db, mailer, client):
        _seed_merchant(tenant_db)
        resp = client.post("/auth/login", json={"email": EMAIL, "password": PASSWORD})
        assert resp.status_code == 403
        assert resp.json()["detail"]["error"]["code"] == "EMAIL_NOT_VERIFIED"

    def test_login_wrong_password_401(self, tenant_db, client):
        _seed_merchant(tenant_db, verified=True)
        resp = client.post("/auth/login", json={"email": EMAIL, "password": "wrongpass1"})
        assert resp.status_code == 401
        assert resp.json()["detail"]["error"]["code"] == "INVALID_CREDENTIALS"

    def test_login_unknown_email_401(self, client):
        resp = client.post("/auth/login", json={"email": "ghost@example.com", "password": PASSWORD})
        assert resp.status_code == 401

    def test_login_success_and_bearer_session(self, tenant_db, client):
        mid = _seed_merchant(tenant_db, verified=True)
        resp = client.post("/auth/login", json={"email": EMAIL, "password": PASSWORD})
        assert resp.status_code == 200
        body = resp.json()
        assert body["merchant_id"] == mid
        headers = {"Authorization": f"Bearer {body['token']}"}
        me = client.get("/auth/me", headers=headers)
        assert me.status_code == 200
        assert me.json()["merchant_id"] == mid
        runs = client.get("/runs", headers=headers)
        assert runs.status_code == 200

    def test_logout_revokes_session(self, tenant_db, client):
        mid = _seed_merchant(tenant_db, verified=True)
        headers = _session_headers(mid)
        assert client.get("/auth/me", headers=headers).status_code == 200
        assert client.post("/auth/logout", headers=headers).status_code == 200
        assert client.get("/auth/me", headers=headers).status_code == 401

    def test_me_with_platform_key(self, tenant_db, client):
        key = auth_mod.create_test_key(Role.ADMIN)
        resp = client.get("/auth/me", headers={"X-API-Key": key})
        assert resp.status_code == 200
        assert resp.json()["platform"] is True


def _google_id_token(email, email_verified=True, name="Google User", kid="testkid"):
    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    priv_pem = priv.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    pub_pem = (
        priv.public_key()
        .public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        .decode()
    )
    now = datetime.now(timezone.utc)
    payload = {
        "iss": "https://accounts.google.com",
        "aud": "test-client",
        "email": email,
        "email_verified": email_verified,
        "name": name,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=5)).timestamp()),
    }
    token = pyjwt.encode(payload, priv_pem, algorithm="RS256", headers={"kid": kid})
    return token, pub_pem, kid


def _patch_google(monkeypatch, pub_pem, kid):
    monkeypatch.setattr(auth_api, "_fetch_google_certs", lambda: {kid: pub_pem})
    monkeypatch.setenv("FPA_GOOGLE_CLIENT_ID", "test-client")


class TestGoogleOAuth:
    def test_google_token_verifies_existing_merchant(self, tenant_db, client, monkeypatch):
        _seed_merchant(tenant_db, verified=False)
        token, pub_pem, kid = _google_id_token(EMAIL)
        _patch_google(monkeypatch, pub_pem, kid)
        resp = client.post("/auth/google/token", json={"id_token": token})
        assert resp.status_code == 200
        body = resp.json()
        assert body["email_verified"] is True
        assert body["token"]
        assert tenant_db.get_merchant_by_email(EMAIL)["email_verified"] == 1

    def test_google_token_creates_new_merchant(self, tenant_db, client, monkeypatch):
        token, pub_pem, kid = _google_id_token("new@example.com")
        _patch_google(monkeypatch, pub_pem, kid)
        resp = client.post("/auth/google/token", json={"id_token": token})
        assert resp.status_code == 200
        merchant = tenant_db.get_merchant_by_email("new@example.com")
        assert merchant is not None
        assert merchant["email_verified"] == 1

    def test_google_token_invalid_401(self, tenant_db, client, monkeypatch):
        monkeypatch.setenv("FPA_GOOGLE_CLIENT_ID", "test-client")
        resp = client.post("/auth/google/token", json={"id_token": "not.a.jwt"})
        assert resp.status_code == 401
        assert resp.json()["detail"]["error"]["code"] == "INVALID_GOOGLE_TOKEN"

    def test_google_unverified_email_400(self, tenant_db, client, monkeypatch):
        token, pub_pem, kid = _google_id_token(EMAIL, email_verified=False)
        _patch_google(monkeypatch, pub_pem, kid)
        resp = client.post("/auth/google/token", json={"id_token": token})
        assert resp.status_code == 400
        assert resp.json()["detail"]["error"]["code"] == "GOOGLE_EMAIL_UNVERIFIED"


def _patch_shopify(monkeypatch, access_token="shopify-access-token"):
    monkeypatch.setenv("FPA_SHOPIFY_CLIENT_ID", "shopify-client")
    monkeypatch.setenv("FPA_SHOPIFY_CLIENT_SECRET", "shopify-secret")
    monkeypatch.setattr(auth_api, "_exchange_shopify_code", lambda shop, code: access_token)
    return access_token


class TestShopifyOAuth:
    def test_install_requires_merchant(self, tenant_db, client, monkeypatch):
        _patch_shopify(monkeypatch)
        assert (
            client.post("/auth/shopify/install", json={"shop": "a.myshopify.com"}).status_code
            == 401
        )
        key = auth_mod.create_test_key(Role.ADMIN)
        resp = client.post(
            "/auth/shopify/install",
            json={"shop": "a.myshopify.com"},
            headers={"X-API-Key": key},
        )
        assert resp.status_code == 400
        assert resp.json()["detail"]["error"]["code"] == "MERCHANT_REQUIRED"

    def test_install_returns_redirect_and_saves_state(self, tenant_db, client, monkeypatch):
        _patch_shopify(monkeypatch)
        mid = _seed_merchant(tenant_db, verified=True)
        resp = client.post(
            "/auth/shopify/install",
            json={"shop": "my-shop"},
            headers=_session_headers(mid),
        )
        assert resp.status_code == 200
        body = resp.json()
        assert "my-shop.myshopify.com" in body["redirect_url"]
        assert tenant_db.get_oauth_state(body["state"])["merchant_id"] == mid

    def test_install_invalid_shop_422(self, tenant_db, client, monkeypatch):
        _patch_shopify(monkeypatch)
        mid = _seed_merchant(tenant_db, verified=True)
        resp = client.post(
            "/auth/shopify/install",
            json={"shop": "not a domain"},
            headers=_session_headers(mid),
        )
        assert resp.status_code == 422

    def test_callback_connects_store(self, tenant_db, client, monkeypatch):
        access_token = _patch_shopify(monkeypatch)
        mid = _seed_merchant(tenant_db, verified=True)
        install = client.post(
            "/auth/shopify/install",
            json={"shop": "my-shop.myshopify.com"},
            headers=_session_headers(mid),
        ).json()
        state = install["state"]
        resp = client.get(
            "/auth/shopify/callback",
            params={"code": "authcode", "state": state, "shop": "my-shop.myshopify.com"},
        )
        assert resp.status_code == 200
        assert resp.json()["status"] == "connected"
        store = tenant_db.get_store("my-shop.myshopify.com")
        assert store is not None
        assert store["merchant_id"] == mid
        assert decrypt_secret(store["access_token_enc"]) == access_token
        assert store["is_active"] == 1
        assert tenant_db.get_oauth_state(state)["used_at"] is not None

    def test_callback_invalid_state_400(self, tenant_db, client, monkeypatch):
        _patch_shopify(monkeypatch)
        resp = client.get(
            "/auth/shopify/callback",
            params={"code": "c", "state": "bogus", "shop": "a.myshopify.com"},
        )
        assert resp.status_code == 400

    def test_callback_state_shop_mismatch_400(self, tenant_db, client, monkeypatch):
        _patch_shopify(monkeypatch)
        mid = _seed_merchant(tenant_db, verified=True)
        state = client.post(
            "/auth/shopify/install",
            json={"shop": "shop-a.myshopify.com"},
            headers=_session_headers(mid),
        ).json()["state"]
        resp = client.get(
            "/auth/shopify/callback",
            params={"code": "c", "state": state, "shop": "shop-b.myshopify.com"},
        )
        assert resp.status_code == 400

    def test_uninstall_deactivates_store(self, tenant_db, client, monkeypatch):
        _patch_shopify(monkeypatch)
        mid = _seed_merchant(tenant_db, verified=True)
        state = client.post(
            "/auth/shopify/install",
            json={"shop": "gone.myshopify.com"},
            headers=_session_headers(mid),
        ).json()["state"]
        assert (
            client.get(
                "/auth/shopify/callback",
                params={"code": "authcode", "state": state, "shop": "gone.myshopify.com"},
            ).status_code
            == 200
        )
        resp = client.post(
            "/auth/shopify/uninstall",
            headers={"X-Shopify-Shop-Domain": "gone.myshopify.com"},
        )
        assert resp.status_code == 200
        assert tenant_db.get_store("gone.myshopify.com")["is_active"] == 0

    def test_shopify_config(self, tenant_db, client, monkeypatch):
        _patch_shopify(monkeypatch)
        resp = client.get("/auth/shopify/config")
        assert resp.status_code == 200
        body = resp.json()
        assert body["client_id"] == "shopify-client"
        assert "read_products" in body["scopes"]


class TestMerchantApiKeys:
    def test_create_list_revoke_and_use_key(self, tenant_db, client, monkeypatch):
        mid = _seed_merchant(tenant_db, verified=True)
        headers = _session_headers(mid)
        create = client.post(
            "/auth/api-keys", json={"label": "prod", "role": "analyst"}, headers=headers
        )
        assert create.status_code == 201
        raw_key = create.json()["api_key"]
        key_hash = create.json()["key_hash"]

        listed = client.get("/auth/api-keys", headers=headers)
        assert listed.status_code == 200
        assert any(k["key_hash"] == key_hash for k in listed.json())

        me = client.get("/auth/me", headers={"X-API-Key": raw_key})
        assert me.status_code == 200
        assert me.json()["merchant_id"] == mid

        revoke = client.delete(f"/auth/api-keys/{key_hash}", headers=headers)
        assert revoke.status_code == 200
        assert client.get("/auth/me", headers={"X-API-Key": raw_key}).status_code == 401

    def test_create_key_invalid_role_422(self, tenant_db, client):
        mid = _seed_merchant(tenant_db, verified=True)
        resp = client.post("/auth/api-keys", json={"role": "admin"}, headers=_session_headers(mid))
        assert resp.status_code == 422
        assert resp.json()["detail"]["error"]["code"] == "INVALID_API_KEY_ROLE"

    def test_revoke_other_merchants_key_404(self, tenant_db, client):
        mid_a = _seed_merchant(tenant_db, email="a@example.com", verified=True)
        mid_b = _seed_merchant(tenant_db, email="b@example.com", verified=True)
        key_hash = client.post(
            "/auth/api-keys", json={"role": "analyst"}, headers=_session_headers(mid_a)
        ).json()["key_hash"]
        resp = client.delete(f"/auth/api-keys/{key_hash}", headers=_session_headers(mid_b))
        assert resp.status_code == 404


class TestMerchantProfile:
    def test_merchant_profile_includes_stores(self, tenant_db, client):
        mid = _seed_merchant(tenant_db, verified=True)
        resp = client.get("/merchants/me", headers=_session_headers(mid))
        assert resp.status_code == 200
        body = resp.json()
        assert body["merchant_id"] == mid
        assert body["email"] == EMAIL
        assert body["stores"] == []

    def test_merchant_stores_scoped(self, tenant_db, client):
        mid = _seed_merchant(tenant_db, email="a@example.com", verified=True)
        _seed_merchant(tenant_db, email="b@example.com", verified=True)
        tenant_db.upsert_store(
            "shop-a.myshopify.com",
            mid,
            "shopify",
            "shop-a",
            access_token_enc="x",
            connected_at="2025-01-01T00:00:00",
        )
        resp = client.get("/merchants/me/stores", headers=_session_headers(mid))
        assert resp.status_code == 200
        assert [s["store_id"] for s in resp.json()] == ["shop-a.myshopify.com"]
