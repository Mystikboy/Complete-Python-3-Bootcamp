"""Card terms: what the tracker believes each card's T&Cs say, freshness, and your corrections."""

from __future__ import annotations

import re
from pathlib import Path

import streamlit as st
import yaml

from tracker.fees import monthly_fee_text
from tracker.reference import bank_profile, catalog_raw, validate_card_yaml
from tracker.tnc_monitor import check_sources, snapshot_record, staleness, url_key

from .common import engine, repo

APP_DIR = Path(__file__).resolve().parent.parent
CONF = {"high": ":green-badge[high confidence]", "medium": ":orange-badge[medium confidence]",
        "low": ":red-badge[low confidence]"}


def page() -> None:
    eng = engine()
    st.title("Card terms")
    st.caption("The rules the tracker calculates with. They're refreshed by the monthly T&C research task "
               "(see README) - and you can correct any card here; corrections are shared with your household "
               "and win over the built-in catalog.")
    held = {c.catalog_id for c in eng.wallet}
    ids = sorted(eng.catalog, key=lambda k: (k not in held, k == "generic", eng.catalog[k].name))
    cid = st.selectbox("Card", ids, format_func=lambda k: ("★ " if k in held else "") + eng.catalog[k].name)
    t = eng.catalog[cid]
    stale_days = int(eng.settings.get("stale_terms_days", 90))
    age, stale = staleness(t, eng.today, stale_days)

    st.markdown(f"### {t.name}")
    st.markdown(f"{CONF.get(t.confidence, t.confidence)} "
                + (":violet-badge[your override]" if t.overridden else "")
                + (f" :red-badge[last verified {age} days ago]" if stale else
                   f" :gray-badge[verified {t.last_verified:%d %b %Y}]" if t.last_verified else ""))
    a, b, c, d = st.columns(4)
    a.metric("Annual fee", f"S${t.annual_fee:,.2f}" if t.annual_fee is not None else "unknown")
    b.metric("Base rate", t.rate_label(t.base_rate))
    c.metric("Earn block", f"S${t.base_block:g}" if t.reward_type != "cashback" else "exact")
    d.metric("Windows follow", "posting date" if t.window_basis == "posting_date" else "transaction date")
    if t.card_type == "debit":
        st.caption("Debit card: paid straight from your bank account, so there is no payment due date.")
    if t.monthly_fee:
        st.caption(monthly_fee_text(t.monthly_fee) + ".")
    if t.notes:
        st.info(t.notes)

    st.markdown("**Bonus rules** (checked top to bottom; first match wins)")
    rows = []
    for r in t.bonuses:
        conds = []
        for cl in r.clauses:
            bits = []
            if cl.channels:
                bits.append("channel: " + ", ".join(sorted(cl.channels)))
            if cl.foreign_currency is not None:
                bits.append("foreign currency" if cl.foreign_currency else "SGD only")
            if cl.mccs is not None:
                bits.append(f"MCCs: {', '.join(cl.mccs.items[:12])}{' ...' if len(cl.mccs.items) > 12 else ''}")
            if cl.exclude_mccs is not None:
                bits.append(f"except MCCs {', '.join(cl.exclude_mccs.items[:6])} ...")
            if cl.exclude_merchants:
                bits.append("not at " + ", ".join(cl.exclude_merchants))
            conds.append("; ".join(bits) or "any purchase")
        rows.append({
            "Rule": r.label, "Rate": t.rate_label(r.rate), "When": "  OR  ".join(conds),
            "Cap": f"S${r.cap.amount:,.0f} {'cashback' if r.cap.unit == 'reward' else 'spend'} per "
                   f"{r.cap.period.replace('_', ' ')}" if r.cap else "none",
            "Minimum": f"S${r.min_spend.amount:,.0f} per {r.min_spend.period.replace('_', ' ')}" if r.min_spend else "",
            "Needs option": r.requires_selection or "",
        })
    if rows:
        st.dataframe(rows, hide_index=True, width="stretch")
    else:
        st.caption("No bonus rules - base rate on all eligible spend.")
    if t.min_spend:
        st.write(f"Card-level minimum: S${t.min_spend.amount:,.0f} per {t.min_spend.period.replace('_', ' ')}.")
    with st.expander("Excluded MCCs (earn nothing)"):
        st.write(", ".join(t.exclusions.items) or "none")
    prof = bank_profile(t.bank)
    st.caption(f"Posting delay estimate for {prof['name']}: local {prof['local']['p50']}-{prof['local']['p90']}, "
               f"online {prof['online']['p50']}-{prof['online']['p90']}, foreign {prof['foreign']['p50']}-"
               f"{prof['foreign']['p90']} business days (replaced by your own data once you log posting dates).")
    if t.sources:
        st.markdown("**Sources**  \n" + "  \n".join(f"- {s}" for s in t.sources))

    st.subheader("Has the T&C page changed?")
    snaps = repo().documents("tnc_snapshots")
    known = [snaps.get(url_key(u)) for u in t.sources]
    if any(known):
        st.caption("Last fingerprinted: " + ", ".join(k["fetched_at"][:10] for k in known if k))
    if st.button("Check the source pages now", disabled=not t.sources):
        with st.spinner("Fetching..."):
            results = check_sources(t, snaps)
        for r in results:
            icon = {"changed": ":orange[CHANGED]", "unchanged": ":green[unchanged]", "new": ":blue[first check]",
                    "error": ":red[could not fetch]"}[r.status]
            st.markdown(f"- {icon} {r.url}" + (f" - {r.error}" if r.error else ""))
            if r.status in ("changed", "new"):
                repo().save_document("tnc_snapshots", url_key(r.url), snapshot_record(r))
        if any(r.status == "changed" for r in results):
            st.warning("A source changed. Re-read it and update this card's rules below if needed.")

    st.subheader("Correct this card's terms")
    st.caption("Edit the definition (same format as tracker/data/cards.yaml - the field guide is at the top of "
               "that file). Set last_verified to today's date when you've checked the T&Cs.")
    raw = repo().card_overrides().get(cid) or catalog_raw()["cards"].get(cid) or t.raw
    text = st.text_area("Definition (YAML)", value=yaml.safe_dump(raw, sort_keys=False, allow_unicode=True),
                        height=380, key=f"yaml_{cid}")
    c1, c2, c3 = st.columns([1, 1, 3])
    if c1.button("Save override", type="primary"):
        try:
            validate_card_yaml(cid, text)
        except ValueError as exc:
            st.error(str(exc))
        else:
            repo().save_document("card_overrides", cid, {"card": yaml.safe_load(text)})
            st.toast("Saved - the whole household now uses your version.")
            st.rerun()
    if t.overridden and c2.button("Remove override"):
        repo().delete_document("card_overrides", cid)
        st.rerun()
    with c3.popover("Save as a new card"):
        st.caption("For a card that isn't in the catalog: start from the closest card (or 'Other card'), "
                   "change the name and rules above, then save it under a new id.")
        new_id = st.text_input("New card id", placeholder="e.g. sc_smart", key=f"newid_{cid}")
        clean = re.sub(r"[^a-z0-9_]", "_", new_id.strip().lower()).strip("_")
        if st.button("Save new card", disabled=not clean, key=f"savenew_{cid}"):
            if clean in eng.catalog:
                st.error(f"'{clean}' already exists - choose another id, or edit that card instead.")
            else:
                try:
                    validate_card_yaml(clean, text)
                except ValueError as exc:
                    st.error(str(exc))
                else:
                    repo().save_document("card_overrides", clean, {"card": yaml.safe_load(text)})
                    st.toast(f"Added '{clean}' - pick it on Cards & limits.")
                    st.rerun()

    log = APP_DIR / "TERMS_CHANGELOG.md"
    if log.exists():
        with st.expander("Catalog change log"):
            st.markdown(log.read_text(encoding="utf-8"))
