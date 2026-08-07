from __future__ import annotations

import os
import tempfile
from datetime import datetime, timezone

import pandas as pd

from src.utils.persistence import Database, get_db, init_db


class TestDatabase:
    def _make_db(self) -> Database:
        tmp = tempfile.mkdtemp()
        db_path = os.path.join(tmp, "test.db")
        return Database(db_path=db_path)

    def test_upsert_and_get_run(self):
        db = self._make_db()
        now = datetime.now(timezone.utc).isoformat()
        db.upsert_run("r1", "retail", "running", now)
        run = db.get_run("r1")
        assert run is not None
        assert run["run_id"] == "r1"
        assert run["domain"] == "retail"
        assert run["status"] == "running"

    def test_upsert_updates_status(self):
        db = self._make_db()
        now = datetime.now(timezone.utc).isoformat()
        db.upsert_run("r1", "retail", "running", now)
        db.upsert_run("r1", "retail", "completed", now, completed_at=now)
        run = db.get_run("r1")
        assert run["status"] == "completed"
        assert run["completed_at"] == now

    def test_list_runs_ordered(self):
        db = self._make_db()
        db.upsert_run("r1", "retail", "running", "2025-01-01T00:00:00")
        db.upsert_run("r2", "retail", "completed", "2025-01-02T00:00:00")
        db.upsert_run("r3", "retail", "running", "2025-01-03T00:00:00")
        runs = db.list_runs()
        assert len(runs) == 3
        assert runs[0]["run_id"] == "r3"
        assert runs[2]["run_id"] == "r1"

    def test_list_runs_limit(self):
        db = self._make_db()
        for i in range(5):
            db.upsert_run(f"r{i}", "retail", "running", f"2025-01-0{i + 1}T00:00:00")
        runs = db.list_runs(limit=3)
        assert len(runs) == 3

    def test_delete_run(self):
        db = self._make_db()
        db.upsert_run("r1", "retail", "running", "2025-01-01T00:00:00")
        db.delete_run("r1")
        assert db.get_run("r1") is None

    def test_get_unknown_run_returns_none(self):
        db = self._make_db()
        assert db.get_run("nonexistent") is None

    def test_put_and_get_artifact(self):
        db = self._make_db()
        db.upsert_run("r1", "retail", "running", "2025-01-01T00:00:00")
        df = pd.DataFrame({"a": [1, 2, 3], "b": [4, 5, 6]})
        db.put_artifact("r1", "feature_data", df)
        result = db.get_artifact("r1", "feature_data")
        assert result is not None
        assert list(result.columns) == ["a", "b"]
        assert len(result) == 3

    def test_has_artifact(self):
        db = self._make_db()
        db.upsert_run("r1", "retail", "running", "2025-01-01T00:00:00")
        assert db.has_artifact("r1", "feature_data") is False
        df = pd.DataFrame({"x": [1]})
        db.put_artifact("r1", "feature_data", df)
        assert db.has_artifact("r1", "feature_data") is True

    def test_artifact_overwrite(self):
        db = self._make_db()
        db.upsert_run("r1", "retail", "running", "2025-01-01T00:00:00")
        db.put_artifact("r1", "data", pd.DataFrame({"v": [1]}))
        db.put_artifact("r1", "data", pd.DataFrame({"v": [2]}))
        result = db.get_artifact("r1", "data")
        assert result is not None
        assert result["v"].iloc[0] == 2

    def test_clear_artifacts(self):
        db = self._make_db()
        db.upsert_run("r1", "retail", "running", "2025-01-01T00:00:00")
        db.put_artifact("r1", "data", pd.DataFrame({"v": [1]}))
        db.clear_artifacts("r1")
        assert db.has_artifact("r1", "data") is False
        assert db.get_run("r1") is not None  # run metadata preserved

    def test_delete_run_cleans_artifacts(self):
        db = self._make_db()
        db.upsert_run("r1", "retail", "running", "2025-01-01T00:00:00")
        db.put_artifact("r1", "data", pd.DataFrame({"v": [1]}))
        db.delete_run("r1")
        assert db.get_run("r1") is None
        assert db.has_artifact("r1", "data") is False

    def test_get_nonexistent_artifact_returns_none(self):
        db = self._make_db()
        assert db.get_artifact("r1", "missing") is None

    def test_singleton_get_db(self):
        from src.utils import persistence

        prev = persistence._db
        try:
            init_db(":memory:")
            db1 = get_db()
            db2 = get_db()
            assert db1 is db2
        finally:
            persistence._db = prev
