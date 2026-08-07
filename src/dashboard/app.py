from __future__ import annotations

import pandas as pd
import streamlit as st

from src.dashboard.helpers import (
    format_duration,
    format_status,
    get_artifact,
    get_connector_health,
    get_evaluation_dict,
    get_feature_df,
    get_forecast_df,
    get_prices_df,
    get_run_summary,
    get_scheduler_status,
    list_runs,
)

st.set_page_config(
    page_title="FPA Dashboard",
    page_icon=":bar_chart:",
    layout="wide",
)

st.markdown(
    """
    <style>
    /* Responsive content container */
    .block-container {
        padding-top: 1.5rem;
        padding-bottom: 1.5rem;
        padding-left: 1rem;
        padding-right: 1rem;
    }

    /* Large screens (>1200px): cap width, center content */
    @media (min-width: 1200px) {
        .block-container {
            max-width: 1100px;
            margin-left: auto;
            margin-right: auto;
        }
    }

    /* Medium screens (768-1200px): generous padding */
    @media (min-width: 768px) and (max-width: 1199px) {
        .block-container {
            padding-left: 2rem;
            padding-right: 2rem;
        }
    }

    /* Small screens (<768px): compact */
    @media (max-width: 767px) {
        .block-container {
            padding-left: 0.5rem;
            padding-right: 0.5rem;
        }
        h1 { font-size: 1.3rem; }
        h2 { font-size: 1.1rem; }
    }

    /* Make all Streamlit tables responsive */
    .stDataFrame { width: 100% !important; }

    /* Responsive chart containers */
    .stPlot { width: 100% !important; }
    </style>
    """,
    unsafe_allow_html=True,
)

st.title("Forecast & Price Optimization Dashboard")


# ---------------------------------------------------------------------------
# Sidebar: run selector
# ---------------------------------------------------------------------------
st.sidebar.header("Navigation")
page = st.sidebar.radio(
    "Go to",
    ["Run History", "Forecast Viewer", "Pricing", "Drift & Evaluation", "Connectors", "Scheduler"],
    index=0,
)

st.sidebar.divider()
runs = list_runs(limit=100)
run_ids = [r["run_id"] for r in runs]
run_map = {r["run_id"]: r for r in runs}

selected_run: str | None = None
if run_ids:
    selected_run = st.sidebar.selectbox(
        "Select Run",
        run_ids,
        format_func=lambda rid: f"{rid[:8]}... ({run_map[rid]['status']})",
    )


# ===========================================================================
# Page: Run History
# ===========================================================================
def _page_run_history() -> None:
    st.header("Run History")
    if not runs:
        st.info("No runs found. Start one from the API or approval console.")
        return

    rows: list[dict] = []
    for r in runs:
        rows.append(
            {
                "Run ID": r["run_id"][:12],
                "Domain": r.get("domain", "N/A"),
                "Status": format_status(r["status"]),
                "Started": r.get("started_at", "")[:19],
                "Duration": format_duration(r.get("started_at", ""), r.get("completed_at")),
                "Errors": r.get("error_count", 0),
            }
        )

    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

    if selected_run:
        st.divider()
        st.subheader(f"Run Details: {selected_run[:12]}...")
        summary = get_run_summary(selected_run)
        if summary:
            col1, col2, col3 = st.columns(3)
            col1.metric("Status", summary.get("status", "N/A"))
            col2.metric("Domain", summary.get("domain", "N/A"))
            col3.metric("Errors", summary.get("error_count", 0))

            available = [
                k.replace("has_", "") for k, v in summary.items() if k.startswith("has_") and v
            ]
            if available:
                st.write("**Available artifacts:**", ", ".join(available))


# ===========================================================================
# Page: Forecast Viewer
# ===========================================================================
def _page_forecast() -> None:
    st.header("Forecast Viewer")
    if not selected_run:
        st.info("Select a run from the sidebar.")
        return

    st.subheader(f"Run: {selected_run[:12]}...")

    df = get_forecast_df(selected_run)
    if df is None:
        st.warning("No forecast/raw_data artifact found for this run.")
        return

    st.write(f"**{len(df)} rows**, entities: {df['entity_id'].nunique()}")

    entities = sorted(df["entity_id"].unique())
    sel_entities = st.multiselect("Filter entities", entities, default=entities[:3])

    if sel_entities:
        filtered = df[df["entity_id"].isin(sel_entities)]
    else:
        filtered = df

    if "timestamp" in filtered.columns:
        filtered = filtered.sort_values("timestamp")

    chart_data = filtered.pivot_table(
        index="timestamp", columns="entity_id", values="target", aggfunc="mean"
    )
    st.line_chart(chart_data, height=400)

    with st.expander("Raw Data"):
        st.dataframe(filtered, use_container_width=True, hide_index=True)


# ===========================================================================
# Page: Pricing
# ===========================================================================
def _page_pricing() -> None:
    st.header("Pricing Recommendations")
    if not selected_run:
        st.info("Select a run from the sidebar.")
        return

    st.subheader(f"Run: {selected_run[:12]}...")

    prices_df = get_prices_df(selected_run)
    if prices_df is not None and len(prices_df) > 0:
        st.write(f"**{len(prices_df)} pricing recommendations**")
        st.dataframe(prices_df, use_container_width=True, hide_index=True)
    else:
        st.info("No pricing artifact found for this run.")

    st.divider()
    st.subheader("Evaluation")
    eval_dict = get_evaluation_dict(selected_run)
    if eval_dict:
        col1, col2, col3 = st.columns(3)
        for i, (k, v) in enumerate(eval_dict.items()):
            col = [col1, col2, col3][i % 3]
            if isinstance(v, float):
                col.metric(k, f"{v:.4f}")
            else:
                col.metric(k, str(v))
    else:
        st.info("No evaluation artifact found.")

    approved = get_artifact(selected_run, "approved_prices")
    if approved is not None and len(approved) > 0:
        st.divider()
        st.subheader("Approved Prices")
        st.dataframe(approved, use_container_width=True, hide_index=True)


# ===========================================================================
# Page: Drift & Evaluation
# ===========================================================================
def _page_drift() -> None:
    st.header("Drift & Evaluation Monitoring")
    if not selected_run:
        st.info("Select a run from the sidebar.")
        return

    st.subheader(f"Run: {selected_run[:12]}...")

    eval_dict = get_evaluation_dict(selected_run)
    if eval_dict:
        st.json(eval_dict)
    else:
        st.info("No evaluation data for this run.")

    raw_df = get_forecast_df(selected_run)
    feat_df = get_feature_df(selected_run)

    if raw_df is not None:
        st.divider()
        st.subheader("Data Quality")
        col1, col2, col3 = st.columns(3)
        col1.metric("Rows", len(raw_df))
        col2.metric("Entities", raw_df["entity_id"].nunique())
        missing = raw_df.isnull().sum().sum()
        col3.metric("Missing Values", missing)

    if feat_df is not None:
        st.divider()
        st.subheader("Feature Data")
        st.write(f"**{len(feat_df)} rows**, columns: {list(feat_df.columns)}")
        with st.expander("Show feature data"):
            st.dataframe(feat_df.head(100), use_container_width=True, hide_index=True)


# ===========================================================================
# Page: Connectors
# ===========================================================================
def _page_connectors() -> None:
    st.header("Connector Health")

    if st.button("Refresh Health Checks"):
        st.rerun()

    results = get_connector_health()
    for r in results:
        status_icon = ":white_check_mark:" if r["status"] == "ok" else ":x:"
        enabled_str = "Enabled" if r.get("enabled", True) else "Disabled"
        with st.expander(f"{status_icon} {r['name']} ({r['type']}) — {enabled_str}"):
            st.write(f"**Status:** {r['status']}")
            st.write(f"**Detail:** {r.get('detail', 'N/A')}")


# ===========================================================================
# Page: Scheduler
# ===========================================================================
def _page_scheduler() -> None:
    st.header("Scheduler Status")

    status = get_scheduler_status()

    col1, col2, col3 = st.columns(3)
    running = status.get("running", False)
    col1.metric(
        "Status",
        ":white_check_mark: Running" if running else ":x: Stopped",
    )
    col2.metric("Cron", status.get("cron", "N/A"))
    col3.metric("Domain", status.get("domain") or "default")

    if status.get("started_at"):
        st.write(f"**Started at:** {status['started_at'][:19]}")
    if status.get("next_run"):
        st.write(f"**Next run:** {status['next_run'][:19]}")

    jobs = status.get("jobs", [])
    if jobs:
        st.divider()
        st.subheader("Scheduled Jobs")
        for job in jobs:
            with st.expander(f"Job: {job.get('id', 'N/A')}"):
                st.write(f"**Next run:** {job.get('next_run_time', 'N/A')}")
    else:
        st.info("No scheduled jobs. Scheduler is not running.")


# ===========================================================================
# Router
# ===========================================================================
PAGE_MAP = {
    "Run History": _page_run_history,
    "Forecast Viewer": _page_forecast,
    "Pricing": _page_pricing,
    "Drift & Evaluation": _page_drift,
    "Connectors": _page_connectors,
    "Scheduler": _page_scheduler,
}

PAGE_MAP[page]()
