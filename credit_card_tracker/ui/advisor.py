"""Which card should I use for this purchase?"""

from __future__ import annotations

import streamlit as st

from tracker.ai_lookup import AiLookupError, ai_available, ai_mcc_lookup
from tracker.ledger import Purchase
from tracker.mcc_lookup import MccCandidate, lookup, normalise_merchant, search_mcc_table
from tracker.models import CHANNELS, MerchantMapping, Transaction
from tracker.reference import category_for_mcc, mcc_description
from tracker.thresholds import all_thresholds

from .common import STATUS_TEXT, channel_label, empty_wallet_hint, engine, me, money, repo, reward_text

MANUAL = "__manual__"


def _candidate_label(c: MccCandidate) -> str:
    return f"{c.mcc} - {c.description}  ({c.confidence}; {c.source})"


def page() -> None:
    eng = engine()
    st.title("Which card should I use?")
    st.caption("Type the purchase. The tracker finds the likely MCC, checks every card's T&Cs, caps, "
               "minimum spends and posting dates, and ranks the cards.")
    if not eng.active_cards():
        empty_wallet_hint()
        return

    c1, c2, c3 = st.columns([3, 1, 1])
    merchant = c1.text_input("Merchant / what you're buying", placeholder="e.g. Shopee, GrabFood, Marriott Tokyo")
    amount = c2.number_input("Amount (S$)", min_value=0.0, value=100.0, step=10.0)
    when = c3.date_input("Purchase date", value=eng.today, format="DD/MM/YYYY")
    c4, c5, c6 = st.columns([2, 1, 1])
    channel = c4.selectbox("How will you pay?", list(CHANNELS), format_func=channel_label, index=3)
    foreign = c5.toggle("Foreign currency", help="Charged in a currency other than SGD (incl. overseas websites).")
    users = eng.settings.get("users", [])
    holder = c6.selectbox("Whose cards?", ["Anyone", *users])

    mappings = repo().merchant_mappings()
    cands = lookup(merchant, mappings) if merchant else []
    ai_key = f"ai::{normalise_merchant(merchant)}::{channel}"
    ai_res = st.session_state.get(ai_key)
    if ai_res:
        cands = [MccCandidate(ai_res.mcc, mcc_description(ai_res.mcc), ai_res.confidence,
                              "Claude web search", ai_res.reasoning)] + [c for c in cands if c.mcc != ai_res.mcc]

    st.markdown("**Merchant category (MCC)**")
    m1, m2 = st.columns([3, 1])
    options = [c.mcc for c in cands] + [MANUAL]
    labels = {c.mcc: _candidate_label(c) for c in cands}
    labels[MANUAL] = "Enter / search an MCC myself"
    choice = m1.selectbox("MCC", options, format_func=lambda o: labels[o], label_visibility="collapsed",
                          disabled=not merchant)
    mcc = ""
    if choice == MANUAL or not cands:
        q = m1.text_input("MCC code or keyword", placeholder="5812 or restaurant", key="mcc_manual")
        hits = search_mcc_table(q) if q else []
        if q.isdigit() and len(q) <= 4:
            mcc = q.zfill(4)
        elif hits:
            pick = m1.selectbox("Matches", hits, format_func=lambda h: f"{h[0]} - {h[1]}")
            mcc = pick[0]
    else:
        mcc = choice
        chosen = next(c for c in cands if c.mcc == choice)
        if chosen.note:
            m1.caption(chosen.note)
        if chosen.confidence not in ("confirmed", "high"):
            m1.caption(":orange[Not confirmed - check your bank app after the first charge and tick "
                       "'MCC confirmed' on the transaction so the tracker learns it.]")

    ok, why = ai_available()
    if m2.button("Ask Claude (web search)", disabled=not (merchant and ok), help=why or
                 "Searches the web for this merchant's MCC. Costs a few cents per lookup.",
                 use_container_width=True):
        with st.spinner("Searching..."):
            try:
                cfg = st.session_state.cfg
                st.session_state[ai_key] = ai_mcc_lookup(merchant, channel_label(channel), model=cfg.anthropic_model)
                st.rerun()
            except AiLookupError as exc:
                st.error(str(exc))
    if ai_res:
        with m2.popover("AI sources"):
            st.write(ai_res.reasoning)
            for s in ai_res.sources:
                st.markdown(f"- {s}")
            if st.button("Save this MCC for the merchant"):
                repo().upsert(MerchantMapping(merchant_key=normalise_merchant(merchant), mcc=ai_res.mcc,
                                              merchant_display=merchant, channel=channel, source="ai",
                                              notes=ai_res.reasoning[:300]))
                st.toast("Saved.")

    if not merchant or amount <= 0:
        st.info("Enter a merchant and amount to see the ranking.")
        _unmet_overview(eng)
        return

    if not mcc:
        st.warning("MCC unknown: only rules that don't depend on the MCC (online / contactless / foreign "
                   "currency) are applied. Pick or search an MCC for an accurate answer.")
    purchase = Purchase(amount, merchant, mcc, channel, foreign)
    results = eng.advise(purchase, when, None if holder == "Anyone" else holder)

    st.subheader("Ranking")
    if mcc:
        st.caption(f"MCC {mcc}: {mcc_description(mcc)} · budget category: {category_for_mcc(mcc)}")
    for rank, ev in enumerate(results, 1):
        with st.container(border=True):
            h1, h2 = st.columns([3, 2])
            h1.markdown(f"#### {rank}. {eng.card_label(ev.card.id)}")
            h1.markdown(f"{STATUS_TEXT[ev.status]} &nbsp; {ev.terms.name}")
            val = f"~{money(ev.net_value)} net value" if ev.terms.reward_type != "cashback" else f"{money(ev.net_value)} net"
            h2.metric("Earns", reward_text(eng, ev.card.id, ev.reward), delta=val, delta_color="off")
            if ev.status == "bonus_min_unmet":
                h2.caption(f"{reward_text(eng, ev.card.id, ev.potential_reward)} if the minimum spend is met")
            d1, d2, d3 = st.columns(3)
            d1.markdown(f"**Posts** ~{ev.posting.typical:%a %d %b}  \n:gray[latest {ev.posting.late:%a %d %b} "
                        f"· {ev.posting.lag.source}]")
            d2.markdown(f"**Counts in window**  \n{ev.window.label}")
            if ev.cap_limit is not None:
                d3.markdown(f"**Bonus cap left**  \n{money(ev.cap_headroom)} of {money(ev.cap_limit)}")
            for m in ev.mins:
                st.progress(min((m.after or m.current) / m.required, 1.0),
                            text=f"{m.label}: {money(m.current)} -> {money(m.after)} of {money(m.required)} "
                                 f"({m.period.label})")
            for g in ev.good:
                st.markdown(f":green[✓ {g}]")
            for w in ev.warnings:
                st.markdown(f":orange[⚠ {w}]")
            for i in ev.info:
                st.markdown(f":blue[ℹ {i}]")
            if st.button("Record this purchase on this card", key=f"rec-{ev.card.id}"):
                repo().upsert(Transaction(txn_date=when, amount=amount, merchant=merchant, card_id=ev.card.id,
                                          mcc=mcc, channel=channel, foreign_currency=foreign, spent_by=me()))
                st.toast(f"Recorded on {eng.card_label(ev.card.id)}.")
                st.rerun()

    if cands and cands[0].confidence not in ("confirmed", "high") and len(cands) > 1:
        st.subheader("If the MCC turns out to be different")
        rows = []
        for c in cands[:5]:
            best = eng.advise(Purchase(amount, merchant, c.mcc, channel, foreign), when,
                              None if holder == "Anyone" else holder)[0]
            rows.append({"MCC": f"{c.mcc} - {c.description}", "Best card": eng.card_label(best.card.id),
                         "Earns": reward_text(eng, best.card.id, best.reward), "Status": best.status})
        st.dataframe(rows, hide_index=True, use_container_width=True)

    _unmet_overview(eng)


def _unmet_overview(eng) -> None:
    ths = [t for t in all_thresholds(eng) if t.kind in ("min", "welcome", "custom_min") and t.status == "unmet"]
    caps = [t for t in all_thresholds(eng) if t.kind == "cap" and t.status != "full"]
    with st.expander("Unmet minimum spends and remaining bonus caps", expanded=bool(ths)):
        if ths:
            st.markdown("**Minimums not yet met**")
            st.dataframe([{"Card": eng.card_label(t.card_id), "Requirement": t.label,
                           "Still needed": t.remaining, "Window": t.period.label,
                           "Days left": t.days_left(eng.today)} for t in ths],
                         hide_index=True, use_container_width=True,
                         column_config={"Still needed": st.column_config.NumberColumn(format="S$%.2f")})
        else:
            st.caption("All minimum spends are met (or none apply).")
        if caps:
            st.markdown("**Bonus caps with room left**")
            st.dataframe([{"Card": eng.card_label(t.card_id), "Cap": t.label.split(": ", 1)[-1],
                           "Left": t.remaining, "Window": t.period.label} for t in caps],
                         hide_index=True, use_container_width=True,
                         column_config={"Left": st.column_config.NumberColumn(format="S$%.2f")})
