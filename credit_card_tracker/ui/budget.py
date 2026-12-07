"""Overall budget: set it, track it, see who/which card spends what."""

from __future__ import annotations

import altair as alt
import pandas as pd
import streamlit as st

from tracker.budget import month_budget, monthly_history
from tracker.reference import category_names

from .common import engine, money, repo

SERIES = "#257de0"  # categorical slot 1 (dataviz reference palette)
REFERENCE = "#666666"  # text-secondary: the budget marker is reference, not data
STATUS = {"over": ":red[Over budget]", "trending_over": ":orange[On pace to go over]",
          "warn": ":orange[80%+ used]", "ok": ":green[On track]", "none": ":gray[No budget]"}


def page() -> None:
    eng = engine()
    st.title("Budget")
    months = sorted({f"{t.txn_date:%Y-%m}" for t in eng.transactions} | {f"{eng.today:%Y-%m}"}, reverse=True)
    month = st.selectbox("Month", months)
    mb = month_budget(eng, month)

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Spent", money(mb.total.spent))
    c2.metric("Budget", money(mb.total.budget) if mb.total.budget else "Not set")
    c3.metric("Projected month end", money(mb.total.projected))
    c4.metric("Safe to spend per day", money(mb.safe_daily_spend) if mb.total.budget else "-",
              help="Budget left divided by the days left in the month.")
    if mb.total.budget:
        st.progress(min(mb.total.pct, 1.0), text=f"Overall: {mb.total.pct:.0%} used · {STATUS[mb.total.status]}")

    st.subheader("By category")
    for line in mb.categories:
        if line.budget:
            st.progress(min(line.pct, 1.0), text=f"**{line.name}** - {money(line.spent)} of {money(line.budget)} "
                                                 f"· projected {money(line.projected)} · {STATUS[line.status]}")
        else:
            st.markdown(f"**{line.name}** - {money(line.spent)} :gray[(no budget set)]")

    a, b = st.columns(2)
    with a:
        st.subheader("By person")
        st.dataframe([{"Person": k, "Spent": v} for k, v in sorted(mb.by_person.items(), key=lambda x: -x[1])],
                     hide_index=True, use_container_width=True,
                     column_config={"Spent": st.column_config.NumberColumn(format="S$%.2f")})
    with b:
        st.subheader("By card")
        st.dataframe([{"Card": k, "Spent": v} for k, v in sorted(mb.by_card.items(), key=lambda x: -x[1])],
                     hide_index=True, use_container_width=True,
                     column_config={"Spent": st.column_config.NumberColumn(format="S$%.2f")})

    st.subheader("Monthly spend, last 12 months")
    hist = pd.DataFrame(monthly_history(eng, 12), columns=["Month", "Spent", "Budget"])
    ymax = max(float(hist[["Spent", "Budget"]].max().max() or 0), 100.0) * 1.1
    scale = alt.Scale(domain=[0, ymax], nice=True)
    base = alt.Chart(hist).encode(x=alt.X("Month:N", title=None, axis=alt.Axis(labelAngle=0, grid=False)))
    bars = base.mark_bar(size=22, color=SERIES, cornerRadiusTopLeft=4, cornerRadiusTopRight=4).encode(
        y=alt.Y("Spent:Q", title="S$", scale=scale,
                axis=alt.Axis(format=",.0f", gridColor="#e6e6e6", gridWidth=1)),
        tooltip=[alt.Tooltip("Month:N"), alt.Tooltip("Spent:Q", format=",.2f", title="Spent (S$)"),
                 alt.Tooltip("Budget:Q", format=",.2f", title="Budget (S$)")],
    )
    budget_ticks = base.mark_tick(color=REFERENCE, thickness=2, size=30).encode(
        y=alt.Y("Budget:Q", scale=scale), tooltip=[alt.Tooltip("Budget:Q", format=",.2f", title="Budget (S$)")])
    st.altair_chart((bars + budget_ticks).properties(height=280), use_container_width=True)
    st.caption("Bars: spending per month. Grey marks: that month's budget.")
    with st.expander("Table view"):
        st.dataframe(hist, hide_index=True, use_container_width=True,
                     column_config={"Spent": st.column_config.NumberColumn(format="S$%.2f"),
                                    "Budget": st.column_config.NumberColumn(format="S$%.2f")})

    _edit_budgets(eng, month)


def _edit_budgets(eng, month: str) -> None:
    st.subheader("Set budgets")
    s = eng.settings
    with st.form("budgets"):
        overall = st.number_input("Default monthly budget (S$)", min_value=0.0,
                                  value=float(s.get("monthly_budget", 0) or 0), step=100.0)
        override = st.number_input(f"Budget for {month} only (leave 0 to use the default)", min_value=0.0,
                                   value=float(s.get("month_overrides", {}).get(month, 0) or 0), step=100.0)
        cats = s.get("category_budgets", {}) or {}
        df = pd.DataFrame([{"Category": c, "Monthly budget": float(cats.get(c, 0) or 0)} for c in category_names()])
        edited = st.data_editor(df, hide_index=True, use_container_width=True, disabled=["Category"],
                                column_config={"Monthly budget": st.column_config.NumberColumn(format="S$%.0f", min_value=0)})
        if st.form_submit_button("Save budgets", type="primary"):
            overrides = dict(s.get("month_overrides", {}) or {})
            if override:
                overrides[month] = override
            else:
                overrides.pop(month, None)
            repo().save_settings({
                "monthly_budget": overall,
                "month_overrides": overrides,
                "category_budgets": {r["Category"]: r["Monthly budget"] for _, r in edited.iterrows()
                                     if r["Monthly budget"]},
            })
            st.toast("Budgets saved for the household.")
            st.rerun()
