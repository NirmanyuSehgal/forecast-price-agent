from __future__ import annotations

import os

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from src.api import app
from src.email_client import EmailClient
from src.utils import crypto


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch, tmp_path):
    """Keep the process env stable across hardening tests."""
    for var in (
        "FPA_ENV",
        "FPA_API_KEYS",
        "FPA_ENCRYPTION_KEY",
        "FPA_ENABLE_DEV_ENDPOINTS",
        "FPA_EMAIL_PROVIDER",
        "FPA_SMTP_HOST",
        "FPA_RESEND_API_KEY",
    ):
        monkeypatch.delenv(var, raising=False)
    # Point the crypto dev fallback at a temp location so the repo's
    # data/encryption.key never interferes.
    monkeypatch.setattr(crypto, "_KEY_FILE", str(tmp_path / "encryption.key"))
    yield


def _load_keys_prod(monkeypatch):
    from src import auth

    monkeypatch.setenv("FPA_ENV", "production")
    monkeypatch.setenv("FPA_API_KEYS", "prodkey:admin")
    auth.load_keys()
    return auth


class TestProdFailFast:
    def test_load_keys_requires_keys_in_production(self, monkeypatch):
        from src import auth

        monkeypatch.setenv("FPA_ENV", "production")
        monkeypatch.delenv("FPA_API_KEYS", raising=False)
        prev = dict(auth._system_store)
        auth._system_store.clear()
        try:
            with pytest.raises(RuntimeError):
                auth.load_keys()
        finally:
            auth._system_store = prev

    def test_load_keys_accepts_keys_in_production(self, monkeypatch):
        from src import auth

        monkeypatch.setenv("FPA_ENV", "production")
        monkeypatch.setenv("FPA_API_KEYS", "prodkey:admin")
        auth.load_keys()
        assert auth._hash_key("prodkey") in auth._system_store

    def test_load_keys_generates_dev_key_outside_production(self, monkeypatch):
        from src import auth

        monkeypatch.delenv("FPA_ENV", raising=False)
        monkeypatch.delenv("FPA_API_KEYS", raising=False)
        auth.load_keys()
        assert len(auth._system_store) == 1

    def test_crypto_fails_fast_in_production_without_key(self, monkeypatch):
        monkeypatch.setenv("FPA_ENV", "production")
        monkeypatch.delenv("FPA_ENCRYPTION_KEY", raising=False)
        with pytest.raises(RuntimeError):
            crypto._load_or_create_key()

    def test_crypto_uses_env_key_in_production(self, monkeypatch):
        monkeypatch.setenv("FPA_ENV", "production")
        key = Fernet.generate_key().decode()
        monkeypatch.setenv("FPA_ENCRYPTION_KEY", key)
        assert crypto._load_or_create_key().decode() == key

    def test_crypto_dev_fallback_generates_key_file(self, monkeypatch):
        monkeypatch.delenv("FPA_ENV", raising=False)
        monkeypatch.delenv("FPA_ENCRYPTION_KEY", raising=False)
        crypto._load_or_create_key()
        assert os.path.exists(crypto._KEY_FILE)


class TestDevEndpoints:
    def test_dev_key_enabled_in_dev(self):
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.post("/auth/dev-key")
        assert resp.status_code == 200

    def test_dev_key_disabled_in_production(self, monkeypatch):
        from src import auth

        _load_keys_prod(monkeypatch)
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.post("/auth/dev-key")
        assert resp.status_code == 404
        assert auth.dev_endpoints_enabled() is False

    def test_dev_key_disabled_when_flag_false(self, monkeypatch):
        from src import auth

        monkeypatch.setenv("FPA_ENABLE_DEV_ENDPOINTS", "false")
        auth.load_keys()
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.post("/auth/dev-key")
        assert resp.status_code == 404

    def test_empty_flag_string_falls_back_to_dev(self, monkeypatch):
        from src import auth

        monkeypatch.setenv("FPA_ENABLE_DEV_ENDPOINTS", "")
        monkeypatch.delenv("FPA_ENV", raising=False)
        assert auth.dev_endpoints_enabled() is True

    def test_empty_flag_string_disables_in_prod(self, monkeypatch):
        from src import auth

        monkeypatch.setenv("FPA_ENABLE_DEV_ENDPOINTS", "")
        monkeypatch.setenv("FPA_ENV", "production")
        assert auth.dev_endpoints_enabled() is False


class TestReadyz:
    def test_readyz_ok(self, monkeypatch):
        monkeypatch.setenv("FPA_API_KEYS", "readykey:admin")
        with TestClient(app) as client:
            resp = client.get("/readyz")
            assert resp.status_code == 200
            body = resp.json()
            assert body["status"] == "ok"
            assert body["checks"]["database"]["status"] == "ok"
            assert body["checks"]["encryption"]["status"] == "ok"
            assert body["checks"]["data_dir"]["status"] == "ok"


class TestMetricsGating:
    def test_metrics_open_in_dev(self):
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.get("/metrics")
        assert resp.status_code == 200

    def test_metrics_requires_auth_in_production(self, monkeypatch):
        _load_keys_prod(monkeypatch)
        client = TestClient(app, raise_server_exceptions=False)
        assert client.get("/metrics").status_code == 401
        ok = client.get("/metrics", headers={"X-API-Key": "prodkey"})
        assert ok.status_code == 200


class TestEmailValidation:
    def test_smtp_requires_host(self):
        with pytest.raises(ValueError):
            EmailClient({"provider": "smtp"})

    def test_resend_requires_api_key(self):
        with pytest.raises(ValueError):
            EmailClient({"provider": "resend"})

    def test_console_is_valid(self):
        client = EmailClient({"provider": "console"})
        assert client.provider == "console"


class TestRunCompletedAt:
    def test_completed_run_sets_completed_at(self, monkeypatch):
        from src import service

        class FakeState:
            next: tuple = ()

        class FakeApp:
            def invoke(self, initial, config=None):
                return None

            def get_state(self, config):
                return FakeState()

            def update_state(self, config, values):
                return None

        monkeypatch.setattr(service, "build_phase5_graph", lambda **kw: FakeApp())
        run_id = service.start_run()
        meta = service.get_run(run_id)
        assert meta["status"] == "completed"
        assert meta["completed_at"] is not None
