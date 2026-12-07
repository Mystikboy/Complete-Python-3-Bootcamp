"""Add, edit, reconcile and import transactions."""

from __future__ import annotations

from datetime import date

import pandas as pd
import streamlit as st

from tracker.importer import build_transactions, read_table
from tracker.mcc_lookup import lookup, normalise_merchant
from tracker.models import CHANNELS, MerchantMapping, Transaction
from tracker.reference import category_names, mcc_description

from .common import card_options, channel_label, engine, me, money, repo, reward_text


def page() -> None:
    eng = engine()
    st.title("Transactions")
    tab_add, tab_list, tab_import = st.tabs(["Add", "All transactions", "Import CSV"])
    with tab_add:
        _add(eng)
    with tab_list:
        _list(eng)
    with tab_import:
        _import(eng)


def _add(eng) -> None:
    opts = card_options(eng)
    users = eng.settings.get("users", [])
    c1, c2, c3 = st.columns([3, 1, 1])
    merchant = c1.text_input("Merchant", key="add_merchant")
    amount = c2.number_input("Amount (S$)", step=1.0, value=0.0, key="add_amount",
                             help="Enter refunds as a negative amount.")
    when = c3.date_input("Transaction date", value=eng.today, format="DD/MM/YYYY", key="add_date")
    c4, c5, c6 = st.columns(3)
    card_id = c4.selectbox("Card", list(opts), format_func=opts.get, key="add_card")
    channel = c5.selectbox("Channel", list(CHANNELS), format_func=channel_label, key="add_channel")
    spent_by = c6.selectbox("Spent by", users, index=users.index(me()) if me() in users else 0, key="add_by")
    cands = lookup(merchant, repo().merchant_mappings()) if merchant else []
    c7, c8, c9 = st.columns(3)
    mcc_default = cands[0].mcc if cands else ""
    mcc = c7.text_input("MCC", value=mcc_default, key=f"add_mcc_{normalise_merchant(merchant)}",
                        help=" | ".join(f"{c.mcc} {c.description} ({c.confidence})" for c in cands[:4])
                        or "4-digit merchant category code")
    if mcc:
        c7.caption(mcc_description(mcc.zfill(4)) if mcc.isdigit() else ":red[MCC must be digits]")
    foreign = c8.toggle("Foreign currency", key="add_fx")
    posted = c9.toggle("Already posted", key="add_posted")
    posted_date = c9.date_input("Posted on", value=eng.today, format="DD/MM/YYYY", key="add_posted_date") if posted else None
    orig_cur = orig_amt = None
    if foreign:
        f1, f2 = st.columns(2)
        orig_cur = f1.text_input("Original currency", value="USD", key="add_cur")
        orig_amt = f2.number_input("Original amount", min_value=0.0, key="add_orig")
    notes = st.text_input("Notes", key="add_notes")
    excl = st.checkbox("Leave out of the budget (e.g. reimbursable)", key="add_excl")
    if st.button("Save transaction", type="primary", disabled=not merchant or amount == 0):
        if mcc and not (mcc.isdigit() and len(mcc) <= 4):
            st.error("MCC must be up to 4 digits.")
            return
        repo().upsert(Transaction(
            txn_date=when, amount=float(amount), merchant=merchant.strip(), card_id=card_id,
            mcc=mcc.zfill(4) if mcc else "", channel=channel, foreign_currency=foreign,
            original_currency=orig_cur or "", original_amount=orig_amt, spent_by=spent_by,
            status="posted" if posted else "pending", posted_date=posted_date, notes=notes,
            exclude_from_budget=excl,
        ))
        st.toast("Saved.")
        for k in ("add_merchant", "add_amount", "add_notes"):
            st.session_state.pop(k, None)
        st.rerun()


def _list(eng) -> None:
    txns = eng.transactions
    if not txns:
        st.caption("No transactions yet.")
        return
    months = sorted({f"{t.txn_date:%Y-%m}" for t in txns}, reverse=True)
    f1, f2, f3 = st.columns(3)
    month = f1.selectbox("Month", ["All", *months])
    copts = card_options(eng, active_only=False)
    card_f = f2.selectbox("Card", ["All", *copts], format_func=lambda k: "All" if k == "All" else copts[k])
    who = f3.selectbox("Spent by", ["All", *eng.settings.get("users", [])])
    shown = [
        t for t in sorted(txns, key=lambda t: (t.txn_date, t.created_at), reverse=True)
        if (month == "All" or f"{t.txn_date:%Y-%m}" == month)
        and (card_f == "All" or t.card_id == card_f)
        and (who == "All" or t.spent_by == who)
    ]
    rows = []
    for t in shown:
        r = eng.result_by_txn.get(t.id)
        led = eng.ledgers.get(t.card_id)
        rows.append({
            "id": t.id, "Date": t.txn_date, "Merchant": t.merchant, "Amount": t.amount,
            "Card": copts.get(t.card_id, "?"), "MCC": t.mcc, "MCC confirmed": t.mcc_confirmed,
            "Category": eng.category(t), "Channel": t.channel, "FX": t.foreign_currency,
            "By": t.spent_by, "Posted": t.status == "posted", "Posted on": t.posted_date,
            "Est. posting": None if not r else (r.posting.actual or r.posting.typical),
            "Window ends": None if not (r and led) else led.period(led.primary_window_kind(), r.basis).end,
            "Reward": "" if not r else reward_text(eng, t.card_id, r.reward),
            "Rule": "" if not r else (r.rule.label if r.rule and r.status == "bonus" else r.status.replace("_", " ")),
            "Not in budget": t.exclude_from_budget, "Notes": t.notes, "Delete": False,
        })
    df = pd.DataFrame(rows)
    st.caption("Tick **Posted** and set **Posted on** when a charge appears on your statement - that teaches "
               "the tracker each bank's real posting delay. Tick **MCC confirmed** once you've seen the MCC "
               "in your bank app; it's remembered for the merchant.")
    edited = st.data_editor(
        df, hide_index=True, use_container_width=True, key="txn_editor",
        disabled=["id", "Card", "Est. posting", "Window ends", "Reward", "Rule"],
        column_config={
            "id": None,
            "Amount": st.column_config.NumberColumn(format="S$%.2f"),
            "Date": st.column_config.DateColumn(format="DD/MM/YYYY"),
            "Posted on": st.column_config.DateColumn(format="DD/MM/YYYY"),
            "Est. posting": st.column_config.DateColumn(format="DD/MM/YYYY"),
            "Window ends": st.column_config.DateColumn(format="DD/MM/YYYY"),
            "Category": st.column_config.SelectboxColumn(options=category_names()),
            "Channel": st.column_config.SelectboxColumn(options=list(CHANNELS)),
            "By": st.column_config.SelectboxColumn(options=eng.settings.get("users", [])),
        },
    )
    if st.button("Save changes", type="primary"):
        _save_edits(eng, df, edited)


def _save_edits(eng, before: pd.DataFrame, after: pd.DataFrame) -> None:
    by_id = {t.id: t for t in eng.transactions}
    changed, mappings = [], []
    for (_, old), (_, new) in zip(before.iterrows(), after.iterrows()):
        t = by_id[old["id"]]
        if new["Delete"]:
            t.deleted = True
            changed.append(t)
            continue
        posted_on = new["Posted on"]
        posted_on = None if pd.isna(posted_on) else pd.Timestamp(posted_on).date()
        mcc = str(new["MCC"] or "").strip()
        if mcc and not (mcc.isdigit() and len(mcc) <= 4):
            st.error(f"{t.merchant}: MCC must be digits.")
            return
        updates = {
            "txn_date": pd.Timestamp(new["Date"]).date(), "merchant": new["Merchant"], "amount": float(new["Amount"]),
            "mcc": mcc.zfill(4) if mcc else "", "mcc_confirmed": bool(new["MCC confirmed"]),
            "category": "" if new["Category"] == eng.category(t) and not t.category else new["Category"],
            "channel": new["Channel"], "foreign_currency": bool(new["FX"]), "spent_by": new["By"] or "",
            "status": "posted" if new["Posted"] else "pending",
            "posted_date": (posted_on or (eng.today if new["Posted"] else None)) if new["Posted"] else None,
            "exclude_from_budget": bool(new["Not in budget"]), "notes": new["Notes"] or "",
        }
        if any(getattr(t, k) != v for k, v in updates.items()):
            newly_confirmed = updates["mcc_confirmed"] and (not t.mcc_confirmed or updates["mcc"] != t.mcc)
            for k, v in updates.items():
                setattr(t, k, v)
            changed.append(t)
            if newly_confirmed and t.mcc:
                mappings.append(MerchantMapping(merchant_key=normalise_merchant(t.merchant), mcc=t.mcc,
                                                merchant_display=t.merchant, channel=t.channel))
    repo().upsert_many(changed)
    repo().upsert_many(mappings)
    st.toast(f"Saved {len(changed)} change(s)" + (f", learned {len(mappings)} MCC(s)" if mappings else ""))
    st.rerun()


def _import(eng) -> None:
    st.write("Upload a CSV exported from your bank or card app. You'll map its columns once.")
    up = st.file_uploader("Statement CSV", type=["csv", "txt"])
    if not up:
        return
    try:
        df = read_table(up.getvalue())
    except Exception as exc:
        st.error(f"Could not read that file: {exc}")
        return
    st.dataframe(df.head(), use_container_width=True)
    cols = list(df.columns)
    none = "(none)"

    def guess(*words):
        for c in cols:
            if any(w in c.lower() for w in words):
                return cols.index(c)
        return 0

    opts = card_options(eng, include_cash=False)
    if not opts:
        st.warning("Add the card on Cards & limits first.")
        return
    a, b, c = st.columns(3)
    card_id = a.selectbox("These transactions are on", list(opts), format_func=opts.get)
    date_col = b.selectbox("Transaction date column", cols, index=guess("trans", "date"))
    merch_col = c.selectbox("Description / merchant column", cols, index=guess("desc", "merchant", "detail"))
    d, e, f = st.columns(3)
    amt_col = d.selectbox("Amount column", cols, index=guess("amount", "sgd", "debit"))
    post_col = e.selectbox("Posting date column (optional)", [none, *cols])
    mcc_col = f.selectbox("MCC column (optional)", [none, *cols])
    g, h, i = st.columns(3)
    positive = g.radio("Purchases appear as", ["positive numbers", "negative numbers"]) == "positive numbers"
    dayfirst = h.radio("Date format", ["day/month/year", "month/day/year"]) == "day/month/year"
    users = eng.settings.get("users", [])
    who = i.selectbox("Spent by", users, index=users.index(me()) if me() in users else 0)
    preview = build_transactions(
        df, card_id, date_col, merch_col, amt_col,
        None if post_col == none else post_col, None if mcc_col == none else mcc_col,
        who, positive, dayfirst, eng.transactions, repo().merchant_mappings(),
    )
    st.write(f"**{len(preview.rows)}** new transaction(s); {preview.duplicates} already in the tracker; "
             f"{preview.skipped} row(s) skipped (no date/amount). Total {money(sum(t.amount for t in preview.rows))}.")
    if preview.rows:
        st.dataframe([{"Date": t.txn_date, "Merchant": t.merchant, "Amount": t.amount, "MCC": t.mcc,
                       "Posted on": t.posted_date} for t in preview.rows[:50]], hide_index=True)
        if st.button("Import", type="primary"):
            repo().upsert_many(preview.rows)
            st.success(f"Imported {len(preview.rows)} transaction(s). Fill in missing MCCs on the list tab.")
