from __future__ import annotations

import os
import sqlite3
import threading
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

import pandas as pd

from ..utils.logging import get_logger

logger = get_logger("persistence")

_DEFAULT_DB = "data/fpa.db"
_DEFAULT_DATA_DIR = "data"
_init_lock = threading.Lock()

_DDL = """
CREATE TABLE IF NOT EXISTS merchants (
    merchant_id    TEXT PRIMARY KEY,
    name           TEXT,
    email          TEXT UNIQUE,
    status         TEXT NOT NULL DEFAULT 'active',
    settings_json  TEXT,
    password_hash  TEXT,
    email_verified INTEGER NOT NULL DEFAULT 0,
    created_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS stores (
    store_id         TEXT PRIMARY KEY,
    merchant_id      TEXT NOT NULL,
    platform         TEXT NOT NULL DEFAULT 'shopify',
    name             TEXT,
    access_token_enc TEXT,
    config_json      TEXT,
    is_active        INTEGER NOT NULL DEFAULT 1,
    connected_at     TEXT
);

CREATE TABLE IF NOT EXISTS api_keys (
    key_hash    TEXT PRIMARY KEY,
    merchant_id TEXT NOT NULL,
    role        TEXT NOT NULL,
    label       TEXT,
    created_at  TEXT NOT NULL,
    revoked_at  TEXT
);

CREATE TABLE IF NOT EXISTS email_verifications (
    token_hash  TEXT PRIMARY KEY,
    merchant_id TEXT NOT NULL,
    expires_at  TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    used_at     TEXT
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash  TEXT PRIMARY KEY,
    merchant_id TEXT NOT NULL,
    role        TEXT NOT NULL,
    expires_at  TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    revoked_at  TEXT
);

CREATE TABLE IF NOT EXISTS oauth_states (
    state       TEXT PRIMARY KEY,
    merchant_id TEXT,
    platform    TEXT NOT NULL,
    shop        TEXT,
    scope       TEXT,
    created_at  TEXT NOT NULL,
    expires_at  TEXT NOT NULL,
    used_at     TEXT
);

CREATE TABLE IF NOT EXISTS runs (
    run_id       TEXT PRIMARY KEY,
    merchant_id  TEXT,
    store_id     TEXT,
    domain       TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'running',
    started_at   TEXT NOT NULL,
    completed_at TEXT,
    paused_before TEXT,
    error_count  INTEGER NOT NULL DEFAULT 0,
    error        TEXT
);

CREATE TABLE IF NOT EXISTS artifacts (
    run_id  TEXT NOT NULL,
    key     TEXT NOT NULL,
    path    TEXT NOT NULL,
    PRIMARY KEY (run_id, key)
);
"""


class BaseDatabase(ABC):
    """Abstract persistence interface shared by SQLite and Postgres backends.

    Provides run metadata + artifact store paths plus the multi-tenant tables
    (merchants, stores, api_keys) introduced in Phase A.
    """

    def __init__(self, data_dir: str = _DEFAULT_DATA_DIR) -> None:
        self._data_dir = Path(data_dir)

    # ------------------------------------------------------------------
    # Merchants
    # ------------------------------------------------------------------
    @abstractmethod
    def upsert_merchant(
        self,
        merchant_id: str,
        name: str | None,
        email: str,
        status: str,
        created_at: str,
        settings_json: str | None = None,
    ) -> None: ...

    @abstractmethod
    def get_merchant(self, merchant_id: str) -> dict[str, Any] | None: ...

    @abstractmethod
    def get_merchant_by_email(self, email: str) -> dict[str, Any] | None: ...

    @abstractmethod
    def list_merchants(self, limit: int = 100) -> list[dict[str, Any]]: ...

    @abstractmethod
    def upsert_merchant_settings(self, merchant_id: str, settings_json: str) -> None: ...

    @abstractmethod
    def get_merchant_settings(self, merchant_id: str) -> dict[str, Any] | None: ...

    @abstractmethod
    def set_merchant_password_hash(self, merchant_id: str, password_hash: str) -> None: ...

    @abstractmethod
    def mark_merchant_verified(self, merchant_id: str) -> None: ...

    # ------------------------------------------------------------------
    # Stores
    # ------------------------------------------------------------------
    @abstractmethod
    def upsert_store(
        self,
        store_id: str,
        merchant_id: str,
        platform: str,
        name: str | None,
        access_token_enc: str | None,
        config_json: str | None = None,
        is_active: bool = True,
        connected_at: str | None = None,
    ) -> None: ...

    @abstractmethod
    def get_store(self, store_id: str) -> dict[str, Any] | None: ...

    @abstractmethod
    def list_stores(self, merchant_id: str | None = None) -> list[dict[str, Any]]: ...

    @abstractmethod
    def delete_store(self, store_id: str) -> None: ...

    # ------------------------------------------------------------------
    # API keys (per-merchant)
    # ------------------------------------------------------------------
    @abstractmethod
    def put_api_key(
        self, key_hash: str, merchant_id: str, role: str, label: str | None, created_at: str
    ) -> None: ...

    @abstractmethod
    def get_api_key_owner(self, key_hash: str) -> dict[str, Any] | None: ...

    @abstractmethod
    def revoke_api_key(self, key_hash: str, revoked_at: str) -> None: ...

    @abstractmethod
    def list_api_keys(self, merchant_id: str | None = None) -> list[dict[str, Any]]: ...

    # ------------------------------------------------------------------
    # Email verifications (magic links)
    # ------------------------------------------------------------------
    @abstractmethod
    def put_verification(
        self, token_hash: str, merchant_id: str, expires_at: str, created_at: str
    ) -> None: ...

    @abstractmethod
    def get_verification(self, token_hash: str) -> dict[str, Any] | None: ...

    @abstractmethod
    def mark_verification_used(self, token_hash: str, used_at: str) -> None: ...

    @abstractmethod
    def recent_verifications(self, merchant_id: str, since: str) -> list[dict[str, Any]]: ...

    # ------------------------------------------------------------------
    # Sessions
    # ------------------------------------------------------------------
    @abstractmethod
    def put_session(
        self,
        token_hash: str,
        merchant_id: str,
        role: str,
        expires_at: str,
        created_at: str,
    ) -> None: ...

    @abstractmethod
    def get_session(self, token_hash: str) -> dict[str, Any] | None: ...

    @abstractmethod
    def revoke_session(self, token_hash: str, revoked_at: str) -> None: ...

    # ------------------------------------------------------------------
    # OAuth states (Google / Shopify)
    # ------------------------------------------------------------------
    @abstractmethod
    def put_oauth_state(
        self,
        state: str,
        merchant_id: str | None,
        platform: str,
        shop: str | None,
        scope: str | None,
        expires_at: str,
        created_at: str,
    ) -> None: ...

    @abstractmethod
    def get_oauth_state(self, state: str) -> dict[str, Any] | None: ...

    @abstractmethod
    def mark_oauth_state_used(self, state: str, used_at: str) -> None: ...

    # ------------------------------------------------------------------
    # Runs
    # ------------------------------------------------------------------
    @abstractmethod
    def upsert_run(
        self,
        run_id: str,
        domain: str,
        status: str,
        started_at: str,
        merchant_id: str | None = None,
        store_id: str | None = None,
        completed_at: str | None = None,
        paused_before: str | None = None,
        error_count: int = 0,
        error: str | None = None,
    ) -> None: ...

    @abstractmethod
    def get_run(self, run_id: str) -> dict[str, Any] | None: ...

    @abstractmethod
    def list_runs(
        self, merchant_id: str | None = None, limit: int = 50
    ) -> list[dict[str, Any]]: ...

    @abstractmethod
    def delete_run(self, run_id: str) -> None: ...

    # ------------------------------------------------------------------
    # Artifacts (disk-backed DataFrames)
    # ------------------------------------------------------------------
    @abstractmethod
    def put_artifact(self, run_id: str, key: str, df: pd.DataFrame) -> None: ...

    @abstractmethod
    def get_artifact(self, run_id: str, key: str) -> pd.DataFrame | None: ...

    @abstractmethod
    def has_artifact(self, run_id: str, key: str) -> bool: ...

    @abstractmethod
    def clear_artifacts(self, run_id: str) -> None: ...

    # ------------------------------------------------------------------
    # Shared path helpers
    # ------------------------------------------------------------------
    def _merchant_for_run(self, run_id: str) -> str | None:
        row = self.get_run(run_id)
        return row.get("merchant_id") if row else None

    def _run_dir(self, merchant_id: str | None, run_id: str) -> Path:
        if merchant_id:
            return self._data_dir / merchant_id / "runs" / run_id
        return self._data_dir / "runs" / run_id

    def _checkpoint_dir(self, merchant_id: str | None) -> Path:
        if merchant_id:
            return self._data_dir / merchant_id / "checkpoints"
        return self._data_dir / "checkpoints"


class Database(BaseDatabase):
    """SQLite persistence backend (dev + tests + single-node prod).

    Multi-tenant from Phase A: ``runs`` carry an optional ``merchant_id`` and
    artifacts/checkpoints are namespaced under ``data/{merchant_id}/``.
    """

    def __init__(self, db_path: str = _DEFAULT_DB, data_dir: str = _DEFAULT_DATA_DIR) -> None:
        super().__init__(data_dir)
        self._db_path = db_path
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._init_schema()

    # ------------------------------------------------------------------
    # Connection helpers (thread-local)
    # ------------------------------------------------------------------
    def _conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(self._db_path, timeout=30)
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA busy_timeout=10000")
            conn.row_factory = sqlite3.Row
            self._local.conn = conn
        return conn

    def _init_schema(self) -> None:
        with _init_lock:
            conn = self._conn()
            conn.executescript(_DDL)
            cols = [r["name"] for r in conn.execute("PRAGMA table_info(runs)").fetchall()]
            if "merchant_id" not in cols:
                conn.execute("ALTER TABLE runs ADD COLUMN merchant_id TEXT")
            if "store_id" not in cols:
                conn.execute("ALTER TABLE runs ADD COLUMN store_id TEXT")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_runs_merchant ON runs (merchant_id)")
            mcols = [r["name"] for r in conn.execute("PRAGMA table_info(merchants)").fetchall()]
            if "password_hash" not in mcols:
                conn.execute("ALTER TABLE merchants ADD COLUMN password_hash TEXT")
            if "email_verified" not in mcols:
                conn.execute(
                    "ALTER TABLE merchants ADD COLUMN email_verified INTEGER NOT NULL DEFAULT 0"
                )
            conn.commit()

    # ------------------------------------------------------------------
    # Merchants
    # ------------------------------------------------------------------
    def upsert_merchant(
        self, merchant_id, name, email, status, created_at, settings_json=None
    ) -> None:
        conn = self._conn()
        conn.execute(
            """INSERT INTO merchants (merchant_id, name, email, status, settings_json, created_at)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(merchant_id) DO UPDATE SET
                   name=excluded.name,
                   email=excluded.email,
                   status=excluded.status,
                   settings_json=excluded.settings_json""",
            (merchant_id, name, email, status, settings_json, created_at),
        )
        conn.commit()

    def get_merchant(self, merchant_id: str) -> dict[str, Any] | None:
        row = (
            self._conn()
            .execute("SELECT * FROM merchants WHERE merchant_id = ?", (merchant_id,))
            .fetchone()
        )
        return dict(row) if row else None

    def get_merchant_by_email(self, email: str) -> dict[str, Any] | None:
        row = self._conn().execute("SELECT * FROM merchants WHERE email = ?", (email,)).fetchone()
        return dict(row) if row else None

    def list_merchants(self, limit: int = 100) -> list[dict[str, Any]]:
        rows = (
            self._conn()
            .execute("SELECT * FROM merchants ORDER BY created_at DESC LIMIT ?", (limit,))
            .fetchall()
        )
        return [dict(r) for r in rows]

    def upsert_merchant_settings(self, merchant_id: str, settings_json: str) -> None:
        conn = self._conn()
        conn.execute(
            """INSERT INTO merchants (merchant_id, settings_json, status, email, created_at)
               VALUES (?, ?, 'active', '', '')
               ON CONFLICT(merchant_id) DO UPDATE SET settings_json=excluded.settings_json""",
            (merchant_id, settings_json),
        )
        conn.commit()

    def get_merchant_settings(self, merchant_id: str) -> dict[str, Any] | None:
        row = (
            self._conn()
            .execute("SELECT settings_json FROM merchants WHERE merchant_id = ?", (merchant_id,))
            .fetchone()
        )
        if row is None:
            return None
        return {"merchant_id": merchant_id, "settings_json": row["settings_json"]}

    def set_merchant_password_hash(self, merchant_id: str, password_hash: str) -> None:
        conn = self._conn()
        conn.execute(
            "UPDATE merchants SET password_hash = ? WHERE merchant_id = ?",
            (password_hash, merchant_id),
        )
        conn.commit()

    def mark_merchant_verified(self, merchant_id: str) -> None:
        conn = self._conn()
        conn.execute(
            "UPDATE merchants SET email_verified = 1 WHERE merchant_id = ?", (merchant_id,)
        )
        conn.commit()

    # ------------------------------------------------------------------
    # Stores
    # ------------------------------------------------------------------
    def upsert_store(
        self,
        store_id,
        merchant_id,
        platform,
        name,
        access_token_enc,
        config_json=None,
        is_active=True,
        connected_at=None,
    ) -> None:
        conn = self._conn()
        conn.execute(
            """INSERT INTO stores (store_id, merchant_id, platform, name, access_token_enc,
                   config_json, is_active, connected_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(store_id) DO UPDATE SET
                   merchant_id=excluded.merchant_id,
                   platform=excluded.platform,
                   name=excluded.name,
                   access_token_enc=excluded.access_token_enc,
                   config_json=excluded.config_json,
                   is_active=excluded.is_active,
                   connected_at=excluded.connected_at""",
            (
                store_id,
                merchant_id,
                platform,
                name,
                access_token_enc,
                config_json,
                int(bool(is_active)),
                connected_at,
            ),
        )
        conn.commit()

    def get_store(self, store_id: str) -> dict[str, Any] | None:
        row = (
            self._conn().execute("SELECT * FROM stores WHERE store_id = ?", (store_id,)).fetchone()
        )
        return dict(row) if row else None

    def list_stores(self, merchant_id: str | None = None) -> list[dict[str, Any]]:
        if merchant_id is not None:
            rows = (
                self._conn()
                .execute(
                    "SELECT * FROM stores WHERE merchant_id = ? ORDER BY connected_at DESC",
                    (merchant_id,),
                )
                .fetchall()
            )
        else:
            rows = (
                self._conn().execute("SELECT * FROM stores ORDER BY connected_at DESC").fetchall()
            )
        return [dict(r) for r in rows]

    def delete_store(self, store_id: str) -> None:
        conn = self._conn()
        conn.execute("DELETE FROM stores WHERE store_id = ?", (store_id,))
        conn.commit()

    # ------------------------------------------------------------------
    # API keys
    # ------------------------------------------------------------------
    def put_api_key(self, key_hash, merchant_id, role, label, created_at) -> None:
        conn = self._conn()
        conn.execute(
            """INSERT INTO api_keys (key_hash, merchant_id, role, label, created_at)
               VALUES (?, ?, ?, ?, ?)""",
            (key_hash, merchant_id, role, label, created_at),
        )
        conn.commit()

    def get_api_key_owner(self, key_hash: str) -> dict[str, Any] | None:
        row = (
            self._conn()
            .execute(
                "SELECT key_hash, merchant_id, role, revoked_at FROM api_keys WHERE key_hash = ?",
                (key_hash,),
            )
            .fetchone()
        )
        return dict(row) if row else None

    def revoke_api_key(self, key_hash: str, revoked_at: str) -> None:
        conn = self._conn()
        conn.execute(
            "UPDATE api_keys SET revoked_at = ? WHERE key_hash = ?",
            (revoked_at, key_hash),
        )
        conn.commit()

    def list_api_keys(self, merchant_id: str | None = None) -> list[dict[str, Any]]:
        if merchant_id is not None:
            rows = (
                self._conn()
                .execute(
                    "SELECT * FROM api_keys WHERE merchant_id = ? ORDER BY created_at DESC",
                    (merchant_id,),
                )
                .fetchall()
            )
        else:
            rows = (
                self._conn().execute("SELECT * FROM api_keys ORDER BY created_at DESC").fetchall()
            )
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Email verifications
    # ------------------------------------------------------------------
    def put_verification(self, token_hash, merchant_id, expires_at, created_at) -> None:
        conn = self._conn()
        conn.execute(
            """INSERT INTO email_verifications (token_hash, merchant_id, expires_at, created_at)
               VALUES (?, ?, ?, ?)""",
            (token_hash, merchant_id, expires_at, created_at),
        )
        conn.commit()

    def get_verification(self, token_hash: str) -> dict[str, Any] | None:
        row = (
            self._conn()
            .execute("SELECT * FROM email_verifications WHERE token_hash = ?", (token_hash,))
            .fetchone()
        )
        return dict(row) if row else None

    def mark_verification_used(self, token_hash: str, used_at: str) -> None:
        conn = self._conn()
        conn.execute(
            "UPDATE email_verifications SET used_at = ? WHERE token_hash = ?",
            (used_at, token_hash),
        )
        conn.commit()

    def recent_verifications(self, merchant_id: str, since: str) -> list[dict[str, Any]]:
        rows = (
            self._conn()
            .execute(
                "SELECT * FROM email_verifications WHERE merchant_id = ? AND created_at >= ? "
                "ORDER BY created_at DESC",
                (merchant_id, since),
            )
            .fetchall()
        )
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Sessions
    # ------------------------------------------------------------------
    def put_session(self, token_hash, merchant_id, role, expires_at, created_at) -> None:
        conn = self._conn()
        conn.execute(
            """INSERT INTO sessions (token_hash, merchant_id, role, expires_at, created_at)
               VALUES (?, ?, ?, ?, ?)""",
            (token_hash, merchant_id, role, expires_at, created_at),
        )
        conn.commit()

    def get_session(self, token_hash: str) -> dict[str, Any] | None:
        row = (
            self._conn()
            .execute("SELECT * FROM sessions WHERE token_hash = ?", (token_hash,))
            .fetchone()
        )
        return dict(row) if row else None

    def revoke_session(self, token_hash: str, revoked_at: str) -> None:
        conn = self._conn()
        conn.execute(
            "UPDATE sessions SET revoked_at = ? WHERE token_hash = ?",
            (revoked_at, token_hash),
        )
        conn.commit()

    # ------------------------------------------------------------------
    # OAuth states
    # ------------------------------------------------------------------
    def put_oauth_state(
        self, state, merchant_id, platform, shop, scope, expires_at, created_at
    ) -> None:
        conn = self._conn()
        conn.execute(
            """INSERT INTO oauth_states (state, merchant_id, platform, shop, scope,
                   expires_at, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (state, merchant_id, platform, shop, scope, expires_at, created_at),
        )
        conn.commit()

    def get_oauth_state(self, state: str) -> dict[str, Any] | None:
        row = (
            self._conn().execute("SELECT * FROM oauth_states WHERE state = ?", (state,)).fetchone()
        )
        return dict(row) if row else None

    def mark_oauth_state_used(self, state: str, used_at: str) -> None:
        conn = self._conn()
        conn.execute("UPDATE oauth_states SET used_at = ? WHERE state = ?", (used_at, state))
        conn.commit()

    # ------------------------------------------------------------------
    # Run metadata
    # ------------------------------------------------------------------
    def upsert_run(
        self,
        run_id,
        domain,
        status,
        started_at,
        merchant_id=None,
        store_id=None,
        completed_at=None,
        paused_before=None,
        error_count=0,
        error=None,
    ) -> None:
        conn = self._conn()
        conn.execute(
            """INSERT INTO runs (run_id, merchant_id, store_id, domain, status, started_at,
                   completed_at, paused_before, error_count, error)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(run_id) DO UPDATE SET
                   status=excluded.status,
                   completed_at=excluded.completed_at,
                   paused_before=excluded.paused_before,
                   error_count=excluded.error_count,
                   error=excluded.error""",
            (
                run_id,
                merchant_id,
                store_id,
                domain,
                status,
                started_at,
                completed_at,
                paused_before,
                error_count,
                error,
            ),
        )
        conn.commit()

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        row = self._conn().execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        return dict(row) if row else None

    def list_runs(self, merchant_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        if merchant_id is not None:
            rows = (
                self._conn()
                .execute(
                    "SELECT * FROM runs WHERE merchant_id = ? ORDER BY started_at DESC LIMIT ?",
                    (merchant_id, limit),
                )
                .fetchall()
            )
        else:
            rows = (
                self._conn()
                .execute("SELECT * FROM runs ORDER BY started_at DESC LIMIT ?", (limit,))
                .fetchall()
            )
        return [dict(r) for r in rows]

    def delete_run(self, run_id: str) -> None:
        conn = self._conn()
        merchant_id = self._merchant_for_run(run_id)
        run_dir = self._run_dir(merchant_id, run_id)
        conn.execute("DELETE FROM artifacts WHERE run_id = ?", (run_id,))
        conn.execute("DELETE FROM runs WHERE run_id = ?", (run_id,))
        conn.commit()
        if run_dir.exists():
            import shutil

            shutil.rmtree(run_dir, ignore_errors=True)

    # ------------------------------------------------------------------
    # Artifact store (disk-backed DataFrames)
    # ------------------------------------------------------------------
    def _artifact_dir(self, run_id: str) -> Path:
        merchant_id = self._merchant_for_run(run_id)
        p = self._run_dir(merchant_id, run_id)
        p.mkdir(parents=True, exist_ok=True)
        return p

    def put_artifact(self, run_id: str, key: str, df: pd.DataFrame) -> None:
        path = self._artifact_dir(run_id) / f"{key}.parquet"
        df.to_parquet(path, index=True)
        conn = self._conn()
        conn.execute(
            """INSERT INTO artifacts (run_id, key, path) VALUES (?, ?, ?)
               ON CONFLICT(run_id, key) DO UPDATE SET path=excluded.path""",
            (run_id, key, str(path)),
        )
        conn.commit()

    def get_artifact(self, run_id: str, key: str) -> pd.DataFrame | None:
        row = (
            self._conn()
            .execute(
                "SELECT path FROM artifacts WHERE run_id = ? AND key = ?",
                (run_id, key),
            )
            .fetchone()
        )
        if row is None:
            return None
        path = Path(row["path"])
        if not path.exists():
            return None
        try:
            return pd.read_parquet(path)
        except Exception:  # noqa: BLE001
            return None

    def has_artifact(self, run_id: str, key: str) -> bool:
        row = (
            self._conn()
            .execute(
                "SELECT 1 FROM artifacts WHERE run_id = ? AND key = ?",
                (run_id, key),
            )
            .fetchone()
        )
        return row is not None

    def clear_artifacts(self, run_id: str) -> None:
        rows = (
            self._conn()
            .execute("SELECT path FROM artifacts WHERE run_id = ?", (run_id,))
            .fetchall()
        )
        for row in rows:
            p = Path(row["path"])
            if p.exists():
                p.unlink()
        merchant_id = self._merchant_for_run(run_id)
        run_dir = self._run_dir(merchant_id, run_id)
        if run_dir.exists():
            import shutil

            shutil.rmtree(run_dir, ignore_errors=True)
        conn = self._conn()
        conn.execute("DELETE FROM artifacts WHERE run_id = ?", (run_id,))
        conn.commit()


class PostgresDatabase(BaseDatabase):
    """Postgres persistence backend for production multi-tenant deployments.

    Activated by setting ``DATABASE_URL`` (or passing ``database_url`` to
    ``init_db``). Uses psycopg3 with the same interface as the SQLite backend.
    """

    def __init__(self, db_url: str, data_dir: str = _DEFAULT_DATA_DIR) -> None:
        super().__init__(data_dir)
        self._db_url = db_url
        self._local = threading.local()
        self._init_schema()

    def _conn(self) -> Any:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            import psycopg

            conn = psycopg.connect(self._db_url)
            self._local.conn = conn
        return conn

    def _execute(self, sql: str, params: tuple[Any, ...] = ()) -> Any:
        conn = self._conn()
        with conn.cursor() as cur:
            cur.execute(sql, params)
            conn.commit()
            return cur

    def _fetchall(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        cur = self._execute(sql, params)
        cols = [d.name for d in cur.description] if cur.description else []
        return [dict(zip(cols, row, strict=False)) for row in cur.fetchall()]

    def _fetchone(self, sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        cur = self._execute(sql, params)
        if cur.description is None:
            return None
        cols = [d.name for d in cur.description]
        row = cur.fetchone()
        return dict(zip(cols, row, strict=False)) if row else None

    def _init_schema(self) -> None:
        with _init_lock:
            conn = self._conn()
            with conn.cursor() as cur:
                cur.execute(_DDL.replace("?", "%s"))
                try:
                    cur.execute("ALTER TABLE runs ADD COLUMN IF NOT EXISTS merchant_id TEXT")
                    cur.execute("ALTER TABLE runs ADD COLUMN IF NOT EXISTS store_id TEXT")
                except Exception:  # noqa: BLE001
                    pass
                try:
                    cur.execute("ALTER TABLE merchants ADD COLUMN IF NOT EXISTS password_hash TEXT")
                    cur.execute(
                        "ALTER TABLE merchants ADD COLUMN IF NOT EXISTS "
                        "email_verified INTEGER NOT NULL DEFAULT 0"
                    )
                except Exception:  # noqa: BLE001
                    pass
                cur.execute("CREATE INDEX IF NOT EXISTS idx_runs_merchant ON runs (merchant_id)")
            conn.commit()

    # ------------------------------------------------------------------
    # Merchants
    # ------------------------------------------------------------------
    def upsert_merchant(
        self, merchant_id, name, email, status, created_at, settings_json=None
    ) -> None:
        self._execute(
            """INSERT INTO merchants (merchant_id, name, email, status, settings_json, created_at)
               VALUES (%s, %s, %s, %s, %s, %s)
               ON CONFLICT(merchant_id) DO UPDATE SET
                   name=excluded.name, email=excluded.email,
                   status=excluded.status, settings_json=excluded.settings_json""",
            (merchant_id, name, email, status, settings_json, created_at),
        )

    def get_merchant(self, merchant_id: str) -> dict[str, Any] | None:
        return self._fetchone("SELECT * FROM merchants WHERE merchant_id = %s", (merchant_id,))

    def get_merchant_by_email(self, email: str) -> dict[str, Any] | None:
        return self._fetchone("SELECT * FROM merchants WHERE email = %s", (email,))

    def list_merchants(self, limit: int = 100) -> list[dict[str, Any]]:
        return self._fetchall("SELECT * FROM merchants ORDER BY created_at DESC LIMIT %s", (limit,))

    def upsert_merchant_settings(self, merchant_id: str, settings_json: str) -> None:
        self._execute(
            """INSERT INTO merchants (merchant_id, settings_json, status, email, created_at)
               VALUES (%s, %s, 'active', '', '')
               ON CONFLICT(merchant_id) DO UPDATE SET settings_json=excluded.settings_json""",
            (merchant_id, settings_json),
        )

    def get_merchant_settings(self, merchant_id: str) -> dict[str, Any] | None:
        row = self._fetchone(
            "SELECT settings_json FROM merchants WHERE merchant_id = %s", (merchant_id,)
        )
        if row is None:
            return None
        return {"merchant_id": merchant_id, "settings_json": row["settings_json"]}

    def set_merchant_password_hash(self, merchant_id: str, password_hash: str) -> None:
        self._execute(
            "UPDATE merchants SET password_hash = %s WHERE merchant_id = %s",
            (password_hash, merchant_id),
        )

    def mark_merchant_verified(self, merchant_id: str) -> None:
        self._execute(
            "UPDATE merchants SET email_verified = 1 WHERE merchant_id = %s",
            (merchant_id,),
        )

    # ------------------------------------------------------------------
    # Stores
    # ------------------------------------------------------------------
    def upsert_store(
        self,
        store_id,
        merchant_id,
        platform,
        name,
        access_token_enc,
        config_json=None,
        is_active=True,
        connected_at=None,
    ) -> None:
        self._execute(
            """INSERT INTO stores (store_id, merchant_id, platform, name, access_token_enc,
                   config_json, is_active, connected_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT(store_id) DO UPDATE SET
                   merchant_id=excluded.merchant_id, platform=excluded.platform,
                   name=excluded.name, access_token_enc=excluded.access_token_enc,
                   config_json=excluded.config_json, is_active=excluded.is_active,
                   connected_at=excluded.connected_at""",
            (
                store_id,
                merchant_id,
                platform,
                name,
                access_token_enc,
                config_json,
                int(bool(is_active)),
                connected_at,
            ),
        )

    def get_store(self, store_id: str) -> dict[str, Any] | None:
        return self._fetchone("SELECT * FROM stores WHERE store_id = %s", (store_id,))

    def list_stores(self, merchant_id: str | None = None) -> list[dict[str, Any]]:
        if merchant_id is not None:
            return self._fetchall(
                "SELECT * FROM stores WHERE merchant_id = %s ORDER BY connected_at DESC",
                (merchant_id,),
            )
        return self._fetchall("SELECT * FROM stores ORDER BY connected_at DESC")

    def delete_store(self, store_id: str) -> None:
        self._execute("DELETE FROM stores WHERE store_id = %s", (store_id,))

    # ------------------------------------------------------------------
    # API keys
    # ------------------------------------------------------------------
    def put_api_key(self, key_hash, merchant_id, role, label, created_at) -> None:
        self._execute(
            "INSERT INTO api_keys (key_hash, merchant_id, role, label, created_at) "
            "VALUES (%s, %s, %s, %s, %s)",
            (key_hash, merchant_id, role, label, created_at),
        )

    def get_api_key_owner(self, key_hash: str) -> dict[str, Any] | None:
        return self._fetchone(
            "SELECT key_hash, merchant_id, role, revoked_at FROM api_keys WHERE key_hash = %s",
            (key_hash,),
        )

    def revoke_api_key(self, key_hash: str, revoked_at: str) -> None:
        self._execute(
            "UPDATE api_keys SET revoked_at = %s WHERE key_hash = %s", (revoked_at, key_hash)
        )

    def list_api_keys(self, merchant_id: str | None = None) -> list[dict[str, Any]]:
        if merchant_id is not None:
            return self._fetchall(
                "SELECT * FROM api_keys WHERE merchant_id = %s ORDER BY created_at DESC",
                (merchant_id,),
            )
        return self._fetchall("SELECT * FROM api_keys ORDER BY created_at DESC")

    # ------------------------------------------------------------------
    # Email verifications
    # ------------------------------------------------------------------
    def put_verification(self, token_hash, merchant_id, expires_at, created_at) -> None:
        self._execute(
            """INSERT INTO email_verifications (token_hash, merchant_id, expires_at, created_at)
               VALUES (%s, %s, %s, %s)""",
            (token_hash, merchant_id, expires_at, created_at),
        )

    def get_verification(self, token_hash: str) -> dict[str, Any] | None:
        return self._fetchone(
            "SELECT * FROM email_verifications WHERE token_hash = %s", (token_hash,)
        )

    def mark_verification_used(self, token_hash: str, used_at: str) -> None:
        self._execute(
            "UPDATE email_verifications SET used_at = %s WHERE token_hash = %s",
            (used_at, token_hash),
        )

    def recent_verifications(self, merchant_id: str, since: str) -> list[dict[str, Any]]:
        return self._fetchall(
            "SELECT * FROM email_verifications WHERE merchant_id = %s AND created_at >= %s "
            "ORDER BY created_at DESC",
            (merchant_id, since),
        )

    # ------------------------------------------------------------------
    # Sessions
    # ------------------------------------------------------------------
    def put_session(self, token_hash, merchant_id, role, expires_at, created_at) -> None:
        self._execute(
            """INSERT INTO sessions (token_hash, merchant_id, role, expires_at, created_at)
               VALUES (%s, %s, %s, %s, %s)""",
            (token_hash, merchant_id, role, expires_at, created_at),
        )

    def get_session(self, token_hash: str) -> dict[str, Any] | None:
        return self._fetchone("SELECT * FROM sessions WHERE token_hash = %s", (token_hash,))

    def revoke_session(self, token_hash: str, revoked_at: str) -> None:
        self._execute(
            "UPDATE sessions SET revoked_at = %s WHERE token_hash = %s",
            (revoked_at, token_hash),
        )

    # ------------------------------------------------------------------
    # OAuth states
    # ------------------------------------------------------------------
    def put_oauth_state(
        self, state, merchant_id, platform, shop, scope, expires_at, created_at
    ) -> None:
        self._execute(
            """INSERT INTO oauth_states (state, merchant_id, platform, shop, scope,
                   expires_at, created_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s)""",
            (state, merchant_id, platform, shop, scope, expires_at, created_at),
        )

    def get_oauth_state(self, state: str) -> dict[str, Any] | None:
        return self._fetchone("SELECT * FROM oauth_states WHERE state = %s", (state,))

    def mark_oauth_state_used(self, state: str, used_at: str) -> None:
        self._execute("UPDATE oauth_states SET used_at = %s WHERE state = %s", (used_at, state))

    # ------------------------------------------------------------------
    # Runs
    # ------------------------------------------------------------------
    def upsert_run(
        self,
        run_id,
        domain,
        status,
        started_at,
        merchant_id=None,
        store_id=None,
        completed_at=None,
        paused_before=None,
        error_count=0,
        error=None,
    ) -> None:
        self._execute(
            """INSERT INTO runs (run_id, merchant_id, store_id, domain, status, started_at,
                   completed_at, paused_before, error_count, error)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT(run_id) DO UPDATE SET
                   status=excluded.status, completed_at=excluded.completed_at,
                   paused_before=excluded.paused_before, error_count=excluded.error_count,
                   error=excluded.error""",
            (
                run_id,
                merchant_id,
                store_id,
                domain,
                status,
                started_at,
                completed_at,
                paused_before,
                error_count,
                error,
            ),
        )

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        return self._fetchone("SELECT * FROM runs WHERE run_id = %s", (run_id,))

    def list_runs(self, merchant_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        if merchant_id is not None:
            return self._fetchall(
                "SELECT * FROM runs WHERE merchant_id = %s ORDER BY started_at DESC LIMIT %s",
                (merchant_id, limit),
            )
        return self._fetchall("SELECT * FROM runs ORDER BY started_at DESC LIMIT %s", (limit,))

    def delete_run(self, run_id: str) -> None:
        merchant_id = self._merchant_for_run(run_id)
        run_dir = self._run_dir(merchant_id, run_id)
        self._execute("DELETE FROM artifacts WHERE run_id = %s", (run_id,))
        self._execute("DELETE FROM runs WHERE run_id = %s", (run_id,))
        if run_dir.exists():
            import shutil

            shutil.rmtree(run_dir, ignore_errors=True)

    # ------------------------------------------------------------------
    # Artifacts
    # ------------------------------------------------------------------
    def _artifact_dir(self, run_id: str) -> Path:
        merchant_id = self._merchant_for_run(run_id)
        p = self._run_dir(merchant_id, run_id)
        p.mkdir(parents=True, exist_ok=True)
        return p

    def put_artifact(self, run_id: str, key: str, df: pd.DataFrame) -> None:
        path = self._artifact_dir(run_id) / f"{key}.parquet"
        df.to_parquet(path, index=True)
        self._execute(
            "INSERT INTO artifacts (run_id, key, path) VALUES (%s, %s, %s) "
            "ON CONFLICT(run_id, key) DO UPDATE SET path=excluded.path",
            (run_id, key, str(path)),
        )

    def get_artifact(self, run_id: str, key: str) -> pd.DataFrame | None:
        row = self._fetchone(
            "SELECT path FROM artifacts WHERE run_id = %s AND key = %s", (run_id, key)
        )
        if row is None:
            return None
        path = Path(row["path"])
        if not path.exists():
            return None
        try:
            return pd.read_parquet(path)
        except Exception:  # noqa: BLE001
            return None

    def has_artifact(self, run_id: str, key: str) -> bool:
        row = self._fetchone(
            "SELECT 1 AS present FROM artifacts WHERE run_id = %s AND key = %s", (run_id, key)
        )
        return row is not None

    def clear_artifacts(self, run_id: str) -> None:
        rows = self._fetchall("SELECT path FROM artifacts WHERE run_id = %s", (run_id,))
        for row in rows:
            p = Path(row["path"])
            if p.exists():
                p.unlink()
        merchant_id = self._merchant_for_run(run_id)
        run_dir = self._run_dir(merchant_id, run_id)
        if run_dir.exists():
            import shutil

            shutil.rmtree(run_dir, ignore_errors=True)
        self._execute("DELETE FROM artifacts WHERE run_id = %s", (run_id,))


# ---------------------------------------------------------------------------
# Singleton accessor / factory
# ---------------------------------------------------------------------------

_db: BaseDatabase | None = None


def _create_default() -> BaseDatabase:
    url = os.environ.get("DATABASE_URL")
    if url:
        logger.info("using_postgres_backend")
        return PostgresDatabase(url)
    return Database()


def get_db() -> BaseDatabase:
    global _db
    if _db is None:
        _db = _create_default()
    return _db


def init_db(db_path: str | None = None, database_url: str | None = None) -> BaseDatabase:
    global _db
    url = database_url or os.environ.get("DATABASE_URL")
    if url:
        _db = PostgresDatabase(url)
    elif db_path:
        _db = Database(db_path)
    elif _db is None:
        _db = _create_default()
    return _db
