"""NetLift Streamlit dashboard entry point."""

import csv
import hashlib

import pandas as pd
import streamlit as st

from dashboard.batch import BatchSummary, make_batch_csv, score_batch
from dashboard.model_evidence import model_evidence
from dashboard.monitoring import monitoring
from dashboard.policy_comparison import policy_comparison

DEMO_CSV = b"""customer_id,f0,f1,f2,f3,f4,f5,f6,f7,f8,f9,f10,f11
customer-001,0.2,0,0,1.5,0,0,0,0,0,0,0,0
mock-insufficient-evidence:002,0.4,0,0,0.5,0,0,0,0,0,0,0,0
mock-insufficient-control-data:003,0.5,0,0,0.7,0,0,0,0,0,0,0,0
mock-sleeping-dog:004,0.6,0,0,0.8,0,0,0,0,0,0,0,0
"""
VERDICTS = {
    "confident": "Confident",
    "insufficient_evidence": "Insufficient evidence",
    "insufficient_control_data": "Insufficient control data",
}
ACTIONS = {"contact": "Contact", "suppress": "Suppress", "no_action": "No action"}


def show_results(scores: pd.DataFrame, summary: BatchSummary) -> None:
    """Show scores, abstention verdicts and per-customer evidence."""
    if summary.is_mock:
        st.info("Mock data · illustrative scores")
    st.caption(f"Model version: {summary.model_version}")
    row_count, evidence, controls = st.columns(3)
    counts = summary.verdict_counts
    row_count.metric("Customers scored", summary.row_count)
    evidence.metric("Insufficient evidence", counts.get("insufficient_evidence", 0))
    controls.metric(
        "Insufficient control data", counts.get("insufficient_control_data", 0)
    )

    table = pd.DataFrame(
        {
            "Customer ID": scores["customer_id"],
            "Uplift (pp)": scores["uplift_score"] * 100,
            "Recommendation": scores["recommendation"].map(ACTIONS),
            "Verdict": scores["verdict"].map(VERDICTS),
        }
    )
    st.dataframe(
        table,
        hide_index=True,
        width="stretch",
        column_config={"Uplift (pp)": st.column_config.NumberColumn(format="%.2f")},
    )

    selected = st.selectbox(
        "Customer detail",
        options=range(len(scores)),
        format_func=lambda index: scores.iloc[index]["customer_id"],
    )
    row = scores.iloc[selected]
    if row["verdict"] == "insufficient_evidence":
        st.info("Insufficient evidence · the uplift interval includes zero.")
    elif row["verdict"] == "insufficient_control_data":
        st.warning(
            "Insufficient control data · the segment has too few control events."
        )
    low, high = row["uplift_ci_95"]
    st.write(
        f"**{ACTIONS[row['recommendation']]}** · "
        f"{row['uplift_score'] * 100:+.2f} pp uplift · "
        f"95% decile-level interval [{low * 100:+.2f}, {high * 100:+.2f}] pp"
    )
    st.caption(
        f"Decile {row['decile']} · Segment: {row['segment_label'].replace('_', ' ')} · "
        f"Scored at {row['scored_at']}"
    )
    st.metric(
        "Expected incremental profit per contact",
        f"{row['expected_incremental_profit']:,.2f}",
    )
    drivers = row["top_drivers"]
    if drivers:
        st.dataframe(drivers, hide_index=True, width="stretch")


def show_fixed_budget_plan(
    scores: pd.DataFrame, summary: BatchSummary, cost: float, margin: float
) -> None:
    """Create a target list from this batch with T55's shared fixed-budget policy."""
    st.subheader("Fixed-budget target list")
    try:
        from netlift.decision.policy import select_contacts
    except ModuleNotFoundError as exc:
        if exc.name not in {"netlift", "netlift.decision", "netlift.decision.policy"}:
            raise
        st.info("Budget planning needs the T55 decision layer in this environment.")
        return

    budget = st.number_input(
        "Campaign budget", min_value=0.0, value=20.0, step=0.01, format="%.2f"
    )
    # Use integer minor units so a budget of 0.30 buys three contacts at 0.10.
    cost_cents = round(cost * 100)
    selected = select_contacts(
        scores["uplift_score"],
        scores["recommendation"],
        "fixed_budget",
        contact_cost=cost_cents,
        conversion_margin=round(margin * 100),
        budget=round(budget * 100),
    )
    targets = scores.loc[
        selected, ["customer_id", "uplift_score", "recommendation", "verdict"]
    ].sort_values("uplift_score", ascending=False, kind="stable")
    st.write(
        f"Selected contacts: **{len(targets):,}** · "
        f"Planned spend: **{len(targets) * cost_cents / 100:,.2f}**"
    )
    if targets.empty:
        st.info("No eligible contact fits this budget.")
        return

    targets = targets.assign(
        model_version=summary.model_version,
        is_mock=summary.is_mock,
    )
    st.dataframe(targets, hide_index=True, width="stretch")
    filename = "mock-target-list.csv" if summary.is_mock else "target-list.csv"
    st.download_button(
        "Download target list",
        data=targets.to_csv(index=False).encode("utf-8-sig"),
        file_name=filename,
        mime="text/csv",
    )


def campaign_planner() -> None:

    source = st.radio(
        "Customer source", ["Upload CSV", "Demo customers"], horizontal=True
    )
    if source == "Upload CSV":
        upload = st.file_uploader(
            "Customer CSV",
            type=["csv"],
            help="Include customer_id and numeric feature columns. Campaign inputs set cost and margin for all rows.",
        )
        data = upload.getvalue() if upload is not None else None
    else:
        data = DEMO_CSV

    cost_col, margin_col = st.columns(2)
    cost = cost_col.number_input(
        "Cost per contact", min_value=0.01, value=5.0, format="%.2f"
    )
    margin = margin_col.number_input(
        "Margin per conversion", min_value=0.01, value=200.0, format="%.2f"
    )

    if data is None:
        st.info("Upload a customer CSV or select Demo customers to run batch scoring.")
    run_key = (
        (hashlib.sha256(data).hexdigest(), cost, margin) if data is not None else None
    )
    if (
        st.button("Score customers", type="primary", disabled=data is None)
        and data is not None
    ):
        st.session_state.pop("scored_batch", None)
        try:
            payload, customer_ids = make_batch_csv(data, cost, margin)
            with st.spinner("Scoring customers…"):
                scores, summary = score_batch(payload, customer_ids)
        except (csv.Error, ValueError, RuntimeError) as exc:
            st.error(str(exc))
        else:
            st.session_state["scored_batch"] = (run_key, scores, summary)

    result = st.session_state.get("scored_batch")
    if result is not None and result[0] == run_key:
        show_results(result[1], result[2])
        show_fixed_budget_plan(result[1], result[2], cost, margin)
    elif result is not None and run_key is not None:
        st.info(
            "Inputs changed. Score customers again to see results for these inputs."
        )


def main() -> None:
    st.set_page_config(page_title="NetLift Dashboard", layout="wide")
    st.title("NetLift")
    planner, comparison, evidence, monitor = st.tabs(
        ["Campaign Planner", "Policy Comparison", "Model Evidence", "Monitoring"]
    )
    with planner:
        campaign_planner()
    with comparison:
        policy_comparison()
    with evidence:
        model_evidence()
    with monitor:
        monitoring()


if __name__ == "__main__":
    main()
