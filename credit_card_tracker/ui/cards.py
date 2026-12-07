"""Wallet: the cards you hold, their windows, caps and minimums."""

from __future__ import annotations

import streamlit as st

from tracker.models import WalletCard
from tracker.reference import PERIODS, bank_profile
from tracker.thresholds import card_thresholds, last_window_summary

from .common import engine, money, repo, threshold_row

PERIOD_LABELS = {
    "statement_month": "Statement month", "calendar_month": "Calendar month",
    "calendar_quarter": "Quarter", "card_year": "Card year", "calendar_year": "Calendar year",
}


def page() -> None:
    eng = engine()
    st.title("Cards & limits")
    tab_wallet, tab_add = st.tabs(["Your cards", "Add a card"])
    with tab_add:
        _card_form(eng, None)
    with tab_wallet:
        if not eng.wallet:
            st.info("Add your first card on the **Add a card** tab.")
        for card in sorted(eng.wallet, key=lambda c: (not c.active, c.holder, c.nickname)):
            terms = eng.terms_for(card)
            title = f"{eng.card_label(card.id)} - {terms.name}" + ("" if card.active else " (inactive)")
            with st.expander(title, expanded=card.active):
                if card.active:
                    led = eng.ledgers[card.id]
                    basis = "posting date" if terms.window_basis == "posting_date" else "transaction date"
                    st.caption(f"Statement date: {card.statement_day} of each month · spend windows follow the "
                               f"**{basis}** · confidence in catalog terms: {terms.confidence}")
                    ths = card_thresholds(eng, card.id)
                    for th in ths:
                        threshold_row(th, eng.today)
                    if not ths:
                        st.caption("No caps or minimum spend for this card.")
                    prev = last_window_summary(eng, card.id)
                    if prev:
                        st.markdown("**Last window**")
                        for th in prev:
                            res = "met" if th.status in ("met", "full") else (
                                "not met" if th.kind == "min" else f"{money(th.remaining)} unused")
                            st.caption(f"{th.label} ({th.period.label}): {money(th.used)} of {money(th.limit)} - {res}")
                    lag = led.estimator.lag(card.id, "in_person", False)
                    lag_o = led.estimator.lag(card.id, "online", False)
                    st.caption(f"Posting delay used: in-person {lag.p50}-{lag.p90} business days ({lag.source}); "
                               f"online {lag_o.p50}-{lag_o.p90} ({lag_o.source}).")
                if st.toggle("Edit card details", key=f"edit_{card.id}", value=not card.active):
                    _card_form(eng, card)


def _card_form(eng, card: WalletCard | None) -> None:
    catalog = eng.catalog
    ids = sorted(catalog, key=lambda k: (k == "generic", catalog[k].name))
    key = card.id if card else "new"
    users = eng.settings.get("users", [])
    with st.form(f"card_form_{key}", border=card is None):
        a, b = st.columns(2)
        cat_id = a.selectbox("Card product", ids, format_func=lambda k: catalog[k].name,
                             index=ids.index(card.catalog_id) if card and card.catalog_id in ids else 0)
        nickname = b.text_input("Nickname", value=card.nickname if card else "")
        c, d, e = st.columns(3)
        holder = c.selectbox("Card holder", users, index=users.index(card.holder) if card and card.holder in users else 0)
        last4 = d.text_input("Last 4 digits (optional)", value=card.last4 if card else "", max_chars=4)
        stmt = e.number_input("Statement date (day of month)", 1, 31, value=card.statement_day if card else 1,
                              help="The day your statement is generated. Shown on every statement.")
        f, g, h = st.columns(3)
        af_date = f.date_input("Next annual-fee date", value=card.annual_fee_date if card else None,
                               format="DD/MM/YYYY", help="Usually the card's anniversary month - check last year's statement.")
        af_amt = g.number_input("Annual fee override (S$)", min_value=0.0, value=card.annual_fee_amount if card and card.annual_fee_amount is not None else None,
                                placeholder=f"catalog: {catalog[cat_id].annual_fee}", help="Leave empty to use the catalog fee.")
        approved = h.date_input("Approved / opened on", value=card.approved_date if card else None, format="DD/MM/YYYY")
        i, j, k = st.columns(3)
        limit = i.number_input("Credit limit (S$)", min_value=0.0, value=card.credit_limit if card else None)
        due_default = bank_profile(catalog[cat_id].bank).get("payment_due_days", 25)
        due_days = j.number_input("Payment due (days after statement)", 1, 60,
                                  value=card.payment_due_days if card and card.payment_due_days else due_default)
        terms = catalog[cat_id]
        sel = card.selected_categories if card else []
        selected = k.multiselect(
            "Chosen bonus categories", terms.selectable_categories or sel,
            default=[s for s in sel if s in (terms.selectable_categories or sel)],
            max_selections=terms.max_selections or None,
            help="For cards where you pick categories (e.g. UOB Lady's) or opt into a tier (HSBC EGA 8 mpd).",
        )
        st.markdown("**Your own limits for this card** (optional)")
        l1, l2, l3 = st.columns(3)
        cmin = l1.number_input("Minimum I want to spend", min_value=0.0, value=card.custom_min_spend if card else None)
        cmax = l2.number_input("Maximum I want to spend", min_value=0.0, value=card.custom_max_spend if card else None)
        cper = l3.selectbox("Per", list(PERIODS), format_func=PERIOD_LABELS.get,
                            index=list(PERIODS).index(card.custom_period) if card and card.custom_period in PERIODS else 1)
        st.markdown("**Welcome offer** (optional)")
        w1, w2, w3 = st.columns(3)
        wmin = w1.number_input("Spend required (S$)", min_value=0.0, value=card.welcome_min_spend if card else None)
        wdl = w2.date_input("Deadline", value=card.welcome_deadline if card else None, format="DD/MM/YYYY")
        wrew = w3.text_input("Reward", value=card.welcome_reward if card else "")
        notes = st.text_area("Notes", value=card.notes if card else "", height=68)
        active = st.checkbox("Active", value=card.active if card else True) if card else True
        cols = st.columns([1, 1, 4])
        saved = cols[0].form_submit_button("Save" if card else "Add card", type="primary")
        removed = cols[1].form_submit_button("Delete") if card else False
    if saved:
        obj = card or WalletCard(catalog_id=cat_id, nickname="")
        obj.catalog_id = cat_id
        obj.nickname = nickname.strip() or catalog[cat_id].name
        obj.holder, obj.last4, obj.statement_day = holder, last4.strip(), int(stmt)
        obj.annual_fee_date, obj.annual_fee_amount, obj.approved_date = af_date, af_amt, approved
        obj.credit_limit, obj.payment_due_days = limit, int(due_days)
        obj.selected_categories = list(selected)
        obj.custom_min_spend, obj.custom_max_spend, obj.custom_period = cmin or None, cmax or None, cper
        obj.welcome_min_spend, obj.welcome_deadline, obj.welcome_reward = wmin or None, wdl, wrew
        obj.notes, obj.active = notes, active
        repo().upsert(obj)
        st.toast("Saved.")
        st.rerun()
    if removed and card:
        repo().delete(card)
        st.toast("Deleted.")
        st.rerun()

