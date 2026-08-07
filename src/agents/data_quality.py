from __future__ import annotations

from typing import Any

from ..state import AgentState
from ..utils.logging import get_logger
from ..utils.run_store import get as store_get

logger = get_logger("data_quality")

MISSING_FRAC_WARN = 0.05
MISSING_FRAC_FAIL = 0.20
Z_OUTLIER = 5.0


def data_quality_node(state: AgentState) -> dict[str, Any]:
    """Profile the ingested frame and emit a structured quality report.

    Reads the raw frame from the run store via ``data_refs``. Checks: missing
    values per column, duplicate (entity,timestamp) rows, constant/zero target
    series, and z-score outliers. Writes ``quality_report``; flags ``passed``.
    """
    run_id = state.get("run_id", "default")
    ref = state.get("data_refs", {}).get("raw_data")
    df = store_get(run_id, ref) if ref else None
    if df is None or len(df) == 0:
        return {
            "errors": ["data_quality: no raw_data to profile"],
            "error_count": state.get("error_count", 0) + 1,
        }

    report: dict[str, Any] = {
        "rows": int(len(df)),
        "entities": int(df["entity_id"].nunique()),
        "date_min": str(df["timestamp"].min()),
        "date_max": str(df["timestamp"].max()),
        "missing_frac": {c: float(df[c].isna().mean()) for c in df.columns if c != "entity_id"},
        "duplicate_rows": int(df.duplicated(subset=["entity_id", "timestamp"]).sum()),
        "constant_target_entities": [],
        "outlier_frac": {},
        "passed": True,
        "issues": [],
    }

    # missing value policy
    for c, frac in report["missing_frac"].items():
        if frac >= MISSING_FRAC_FAIL:
            report["passed"] = False
            report["issues"].append(
                f"column '{c}' missing {frac:.1%} (fail >= {MISSING_FRAC_FAIL:.0%})"
            )
        elif frac >= MISSING_FRAC_WARN:
            report["issues"].append(
                f"column '{c}' missing {frac:.1%} (warn >= {MISSING_FRAC_WARN:.0%})"
            )

    if report["duplicate_rows"] > 0:
        report["issues"].append(f"{report['duplicate_rows']} duplicate (entity,timestamp) rows")

    # per-entity checks
    for ent, g in df.groupby("entity_id"):
        target = g["target"].astype(float)
        if target.nunique() <= 1:
            report["constant_target_entities"].append(ent)
            report["issues"].append(f"entity {ent} has constant/zero target")
            report["passed"] = False
        z = (target - target.mean()) / (target.std(ddof=0) + 1e-9)
        out_frac = float((z.abs() > Z_OUTLIER).mean())
        if out_frac > 0:
            report["outlier_frac"][ent] = out_frac

    if report["constant_target_entities"]:
        report["passed"] = False

    logger.info("quality_report", passed=report["passed"], issues=len(report["issues"]))
    n_issues = len(report["issues"])
    return {
        "quality_report": report,
        "findings": [f"Data quality passed={report['passed']} with {n_issues} issue(s)."],
        "errors": [] if report["passed"] else [f"data_quality: {report['issues'][0]}"],
    }
