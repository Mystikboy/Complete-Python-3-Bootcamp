"""Keep / drop recommendations and cards worth adding."""

from __future__ import annotations

import streamlit as st

from tracker.review import review_cards, suggest_additions

from .common import REC_BADGE, engine, money, repo


def page() -> None:
    eng = engine()
    st.title("Card review")
    st.caption("Run this every few months, and before any annual fee bills. *Incremental value* is what you'd "
               "lose if the card disappeared and its purchases went to your next-best card instead. Miles are "
               f"valued at S${eng.settings.get('mile_value', 0.015):.3f} each (change on Settings).")
    months = st.select_slider("Look back", options=[3, 6, 12, 24], value=12, format_func=lambda m: f"{m} months")
    if not eng.active_cards():
        st.info("Add cards and some transactions first.")
        return
    if not eng.transactions:
        st.info("The review needs some transaction history to work with.")

    reviews = review_cards(eng, repo().fee_events(), months)
    st.subheader("Your cards")
    for rv in reviews:
        with st.container(border=True):
            a, b, c, d = st.columns([5, 2, 2, 2])
            a.markdown(f"**{eng.card_label(rv.card.id)}** {REC_BADGE.get(rv.recommendation, rv.recommendation)}  \n"
                       f":gray[{rv.terms.name}]")
            b.metric("Spend", money(rv.spend, decimals=0))
            c.metric("Incremental value", money(rv.incremental_value),
                     help=f"Earned {money(rv.value)}; other cards would have earned "
                          f"{money(rv.value - rv.incremental_value)} on the same purchases.")
            d.metric("Annual fee", money(rv.annual_fee))
            for reason in rv.reasons:
                st.markdown(f"- {reason}")

    st.subheader("Cards that would add the most")
    with st.spinner("Simulating catalog cards on your spending..."):
        adds = suggest_additions(eng, months)
    if not adds:
        st.caption("No catalog card beats your current wallet by more than its annual fee on your spending.")
    for s in adds:
        st.markdown(f"- **{s.terms.name}**: about {money(s.extra_value)} more value a year on "
                    f"{money(s.moved_spend)} of yearly spend, fee {money(s.annual_fee)} "
                    f"-> net {money(s.net)}. :gray[Terms confidence: {s.terms.confidence}]")
    st.caption("Estimates assume you'd move each purchase to whichever card earns most, within caps and minimums.")
