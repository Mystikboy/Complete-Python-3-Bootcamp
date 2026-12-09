"""Annual fees (waiver reminders) and payment due dates."""

from __future__ import annotations

import streamlit as st

from tracker.fees import annual_fee_status, payment_dues, record_fee_outcome
from tracker.ics import build_calendar
from tracker.storage import LocalFolderStorage

from .common import engine, money, repo

BADGE = {"upcoming": ":orange-badge[Due soon]", "billed": ":red-badge[Billed - ask for waiver]",
         "later": ":gray-badge[Later]", "resolved": ":green-badge[Done]", "none": ":gray-badge[No date]",
         "no_fee": ":green-badge[No annual fee]"}
OUTCOMES = {"waived": "Waived", "paid": "Paid", "paid_for_bonus": "Paid (got renewal bonus)",
            "cancelled": "Cancelled the card"}


def page() -> None:
    eng = engine()
    st.title("Fees & payments")
    events = repo().fee_events()

    st.subheader("Annual fees")
    st.caption(f"You're reminded {eng.settings.get('af_alert_days', 30)} days ahead (change on Settings). "
               "Most banks will only reverse a fee within about 30-60 days of it billing.")
    statuses = sorted((annual_fee_status(eng, events, c) for c in eng.active_cards()),
                      key=lambda s: (s.days_until is None, s.days_until if s.days_until is not None else 0))
    for s in statuses:
        with st.container(border=True):
            a, b = st.columns([3, 2])
            a.markdown(f"**{eng.card_label(s.card.id)}** {BADGE.get(s.status, '')}")
            a.write(s.message)
            if s.status in ("upcoming", "billed"):
                a.caption(f"How: {s.tip}")
            rate = s.waiver_rate
            b.metric("Fee", money(s.amount) if s.amount is not None else "unknown",
                     delta=f"waived {rate:.0%} of the time" if rate is not None else None, delta_color="off")
            if s.fee_date and s.status in ("upcoming", "billed", "later") and s.amount != 0:
                if s.status == "later":
                    with st.popover("Log an outcome early"):
                        _outcome_form(s, eng)
                else:
                    _outcome_form(s, eng)
            if s.history:
                with st.expander("History"):
                    for e in s.history:
                        st.write(f"{e.fee_date:%b %Y}: {OUTCOMES.get(e.outcome, e.outcome)}"
                                 f"{' via ' + e.channel if e.channel else ''}{' - ' + e.notes if e.notes else ''}")

    st.subheader("Payment due dates")
    dues = payment_dues(eng)
    st.dataframe([{
        "Card": eng.card_label(d.card.id), "Statement": d.statement_date, "Due": d.due_date,
        "Days left": d.days_until, "Tracked spend on statement": d.statement_spend,
        "": "Due soon" if d.status == "soon" else "",
    } for d in dues], hide_index=True, width="stretch", column_config={
        "Statement": st.column_config.DateColumn(format="DD MMM YYYY"),
        "Due": st.column_config.DateColumn(format="DD MMM YYYY"),
        "Tracked spend on statement": st.column_config.NumberColumn(format="S$%.2f")})
    st.caption("Due dates use each bank's usual grace period (editable per card). Your statement is the final word.")

    st.subheader("Calendar reminders")
    ics = build_calendar(eng)
    c1, c2 = st.columns(2)
    c1.download_button("Download calendar (.ics)", ics, file_name="card-tracker.ics", mime="text/calendar",
                       help="Import into Outlook / Google / Apple Calendar. Re-download after changes.")
    storage = st.session_state.storage
    if isinstance(storage, LocalFolderStorage):
        if c2.button("Save calendar into the shared folder"):
            (storage.folder / "card-tracker.ics").write_text(ics, encoding="utf-8")
            st.toast(f"Saved {storage.folder / 'card-tracker.ics'}")


def _outcome_form(s, eng) -> None:
    with st.form(f"af_{s.card.id}", border=False):
        c1, c2, c3 = st.columns(3)
        outcome = c1.selectbox("Outcome", list(OUTCOMES), format_func=OUTCOMES.get)
        when = c2.date_input("Date", value=eng.today, format="DD/MM/YYYY")
        how = c3.selectbox("Asked via", ["chat", "phone", "app / digibot", "automatic"])
        notes = st.text_input("Notes (e.g. offered 10k miles to pay)")
        if st.form_submit_button("Log outcome"):
            ev = record_fee_outcome(s.card, outcome, when, notes, how, s.amount)
            repo().upsert(ev)
            repo().upsert(s.card)
            st.toast("Logged - next annual-fee date moved forward a year.")
            st.rerun()
