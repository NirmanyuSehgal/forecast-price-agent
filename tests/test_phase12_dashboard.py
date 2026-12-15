from __future__ import annotations

from src.utils.dashboard_helpers import (
    format_duration,
    format_status,
    get_connector_health,
    get_evaluation_dict,
    get_run_summary,
    list_runs,
)


class TestFormatStatus:
    def test_running(self):
        assert "Running" in format_status("running")

    def test_completed(self):
        assert "Completed" in format_status("completed")

    def test_awaiting_approval(self):
        assert "Approval" in format_status("awaiting_approval")

    def test_failed(self):
        assert "Failed" in format_status("failed")

    def test_unknown(self):
        assert format_status("unknown") == "unknown"


class TestFormatDuration:
    def test_seconds(self):
        result = format_duration("2024-01-01T00:00:00", "2024-01-01T00:00:30")
        assert result == "30s"

    def test_minutes(self):
        result = format_duration("2024-01-01T00:00:00", "2024-01-01T00:02:30")
        assert result == "2m 30s"

    def test_hours(self):
        result = format_duration("2024-01-01T00:00:00", "2024-01-01T01:30:00")
        assert result == "1h 30m"

    def test_none_completed(self):
        result = format_duration("2024-01-01T00:00:00")
        assert result != "N/A"
        assert "h" in result or "m" in result or "s" in result

    def test_invalid(self):
        result = format_duration("not-a-date", "also-not-a-date")
        assert result == "N/A"


class TestListRuns:
    def test_returns_list(self):
        result = list_runs(limit=10)
        assert isinstance(result, list)

    def test_limit_respected(self):
        result = list_runs(limit=5)
        assert len(result) <= 5


class TestGetRunSummary:
    def test_unknown_run(self):
        result = get_run_summary("nonexistent_run_id_xyz")
        assert result == {}


class TestGetEvaluationDict:
    def test_unknown_run(self):
        result = get_evaluation_dict("nonexistent_run_id_xyz")
        assert result is None


class TestConnectorHealth:
    def test_returns_list(self):
        results = get_connector_health()
        assert isinstance(results, list)
        assert len(results) > 0
        for r in results:
            assert "name" in r
            assert "status" in r
            assert r["status"] in ("ok", "error")
