from __future__ import annotations

from typing import Any

from ..models import ElasticityEstimator
from ..state import AgentState
from ..utils.logging import get_logger
from ..utils.run_store import get as store_get
from ..utils.run_store import to_native

logger = get_logger("elasticity")


def elasticity_node(state: AgentState) -> dict[str, Any]:
    """Estimate per-entity price elasticity and promo uplift from history.

    Reads the raw canonical frame from the run store (needs ``price``/``promo``
    covariates), fits a demand model per entity (DML or OLS based on config),
    and stores the ``ElasticityResult`` in the run store + a serializable
    summary in state.
    """
    run_id = state.get("run_id", "default")
    ref = state.get("data_refs", {}).get("raw_data")
    df = store_get(run_id, ref) if ref else None
    if df is None or len(df) == 0:
        return {
            "errors": ["elasticity: no raw_data available"],
            "error_count": state.get("error_count", 0) + 1,
        }
    if "price" not in df.columns:
        return {
            "errors": ["elasticity: 'price' column required to estimate elasticity"],
            "error_count": state.get("error_count", 0) + 1,
        }

    price_col = "price"
    promo_col = "promo" if "promo" in df.columns else "promo"
    method = str(state.get("elasticity_method", "dml"))
    estimator = ElasticityEstimator(price_col=price_col, promo_col=promo_col, method=method)
    result = estimator.fit(df)

    from ..utils.run_store import put as store_put

    store_put(run_id, "elasticity", result)

    ci_own = result.metadata.get("ci_own", {})
    ci_cross = result.metadata.get("ci_cross", {})

    summary: dict[str, Any] = {
        "entity_ids": result.entity_ids,
        "elasticity": result.elasticity,
        "cross_elasticity": getattr(result, "cross_elasticity", {}),
        "comp_base_price": getattr(result, "comp_base_price", {}),
        "promo_uplift": result.promo_uplift,
        "base_price": result.base_price,
        "r_squared": result.r_squared,
        "method": getattr(result, "method", "ols"),
        "ci_own": ci_own,
        "ci_cross": ci_cross,
        "mean_elasticity": (
            float(sum(result.elasticity.values()) / len(result.elasticity))
            if result.elasticity
            else None
        ),
    }
    mean_elas: float = float(summary.get("mean_elasticity") or 0.0)
    used_method = summary.get("method", "ols")
    logger.info(
        "elasticity_estimated",
        entities=len(result.entity_ids),
        mean_elasticity=round(mean_elas, 3),
        method=used_method,
        has_competitor=bool(summary.get("cross_elasticity")),
    )
    return {
        "elasticity": to_native(summary),
        "error_count": state.get("error_count", 0),
        "findings": [
            f"Estimated elasticity ({used_method}) for {len(result.entity_ids)} entities; "
            f"mean |elasticity|={abs(mean_elas):.2f}."
        ],
    }
