from __future__ import annotations

import streamlit as st

from tracker.alerts import collect_alerts
from tracker.budget import month_budget
from tracker.ledger import reward_value
from tracker.thresholds import card_thresholds

from .common import empty_wallet_hint, engine, money, repo, threshold_row


def page() -> None:
    eng = engine()
    st.title("Dashboard")
    if not eng.wallet:
        empty_wallet_hint()

    mb = month_budget(eng)
    month_start = eng.today.replace(day=1)
    rewards_value = sum(
        reward_value(eng.ledgers[r.txn.card_id].terms, r.reward, eng.settings)
        for led in eng.ledgers.values() for r in led.results if r.txn.txn_date >= month_start
    )
    miles = sum(
        r.reward for led in eng.ledgers.values() if led.terms.reward_type == "miles"
        for r in led.results if r.txn.txn_date >= month_start
    )
    c1, c2, c3, c4 = st.columns(4)
    c1.metric(f"Spent in {eng.today:%B}", money(mb.total.spent),
              help="Purchases dated this month (refunds netted), excluding items marked 'not in budget'.")
    c2.metric("Budget left", money(mb.total.remaining) if mb.total.budget else "No budget set",
              delta=f"{mb.total.pct:.0%} used" if mb.total.budget else None, delta_color="off")
    c3.metric("On pace for", money(mb.total.projected),
              delta=money(mb.total.projected - mb.total.budget) + " vs budget" if mb.total.budget else None,
              delta_color="inverse")
    c4.metric("Rewards this month", f"{miles:,.0f} miles", delta=f"~{money(rewards_value)} value", delta_color="off")

    alerts = collect_alerts(eng, repo().fee_events())
    st.subheader("Needs attention")
    if not alerts:
        st.success("Nothing urgent: no fees due, no minimums at risk, budget on track.")
    for a in alerts[:12]:
        box = {"urgent": st.error, "warning": st.warning, "info": st.info}[a.level]
        box(f"**{a.title}**  \n{a.detail}")
    if len(alerts) > 12:
        with st.expander(f"{len(alerts) - 12} more"):
            for a in alerts[12:]:
                st.write(f"- **{a.title}**: {a.detail}")

    if eng.active_cards():
        st.subheader("Card spend windows right now")
        cols = st.columns(2)
        for i, card in enumerate(eng.active_cards()):
            with cols[i % 2].container(border=True):
                terms = eng.terms_for(card)
                st.markdown(f"**{eng.card_label(card.id)}**  \n:gray[{terms.name}]")
                ths = card_thresholds(eng, card.id)
                if not ths:
                    st.caption("No caps or minimums on this card - earns its base rate on everything eligible.")
                for th in ths:
                    threshold_row(th, eng.today)

    st.subheader("Latest transactions")
    recent = sorted(eng.transactions, key=lambda t: (t.txn_date, t.created_at), reverse=True)[:10]
    if not recent:
        st.caption("No transactions yet. Add one on **Transactions** or from **Which card?**.")
    else:
        rows = []
        for t in recent:
            r = eng.result_by_txn.get(t.id)
            rows.append({
                "Date": t.txn_date, "Merchant": t.merchant, "Amount": t.amount,
                "Card": eng.card_label(t.card_id), "By": t.spent_by,
                "Status": t.status, "Counts in window ending": (
                    eng.ledgers[t.card_id].period(eng.ledgers[t.card_id].primary_window_kind(), r.basis).end
                    if r else None),
            })
        st.dataframe(rows, hide_index=True, use_container_width=True,
                     column_config={"Amount": st.column_config.NumberColumn(format="S$%.2f")})
