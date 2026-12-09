"""Shared UI helpers."""

from __future__ import annotations

import threading
from datetime import date

import streamlit as st

from tracker.engine import Engine
from tracker.models import CHANNELS
from tracker.repository import Repository
from tracker.thresholds import Threshold

STATUS_TEXT = {
    "bonus": ":green-badge[Bonus rate]",
    "base": ":gray-badge[Base rate]",
    "bonus_min_unmet": ":orange-badge[Bonus locked - min spend not met]",
    "excluded": ":red-badge[No rewards]",
}

REC_BADGE = {
    "KEEP": ":green-badge[KEEP]",
    "KEEP IF WAIVED": ":orange-badge[KEEP IF WAIVED]",
    "DROP": ":red-badge[DROP]",
    "NEW": ":blue-badge[NEW]",
    "KEEP (BACKUP)": ":gray-badge[KEEP (BACKUP)]",
    "REVIEW": ":gray-badge[REVIEW]",
}


def repo() -> Repository:
    return st.session_state.repo


def engine(today: date | None = None) -> Engine:
    return Engine.from_repo(repo(), today)


def me() -> str:
    return st.session_state.get("me", "")


def money(x: float | None, cur: str = "S$", decimals: int = 2) -> str:
    if x is None:
        return "-"
    sign = "-" if x < 0 else ""
    return f"{sign}{cur}{abs(x):,.{decimals}f}"


def reward_text(eng: Engine, card_id: str, reward: float) -> str:
    terms = eng.terms_for(eng.card_by_id[card_id]) if card_id in eng.card_by_id else None
    if terms is None:
        return "-"
    if terms.reward_type == "cashback":
        return money(reward)
    return f"{reward:,.0f} {terms.unit}"


def channel_label(c: str) -> str:
    return CHANNELS.get(c, c)


def card_options(eng: Engine, include_cash: bool = True, active_only: bool = True) -> dict[str, str]:
    opts = {c.id: eng.card_label(c.id) for c in (eng.active_cards() if active_only else eng.wallet)}
    if include_cash:
        opts[""] = "Cash / debit / not tracked"
    return opts


def threshold_row(th: Threshold, today: date) -> None:
    """One progress bar line for a cap / minimum / own limit."""
    pct = min(max(th.pct, 0.0), 1.0)
    st.progress(pct, text=f"**{th.label}** - {money(th.used)} of {money(th.limit)} ({th.period.label})")
    bits = []
    if th.kind in ("cap", "custom_max"):
        if th.status in ("full", "over"):
            bits.append(":red[Limit reached]")
        else:
            bits.append(f"{money(th.remaining)} left")
    elif th.kind == "fee_waiver":
        bits.append(":green[Fee waived this month]" if th.status == "met" else f":orange[{th.note}]")
    else:
        bits.append(":green[Met]" if th.status == "met" else f":orange[{money(th.remaining)} to go]")
    bits.append(f"{th.days_left(today)} day(s) left in window")
    if th.pending:
        bits.append(f"{money(th.pending)} still pending")
    if th.at_risk:
        bits.append(f":orange[{money(th.at_risk)} may post after {th.period.end:%d %b}]")
    st.caption(" · ".join(bits))


def empty_wallet_hint() -> None:
    st.info(
        "No cards yet. Add the cards you and your spouse hold on **Cards & limits** "
        "(pick from the catalog, set each card's statement date and annual-fee date)."
    )


def onedrive_login_panel(storage) -> None:
    """Device-code sign-in for the OneDrive (Microsoft Graph) backend."""
    provider = getattr(storage, "token_provider_obj", None)
    st.subheader("Sign in to OneDrive")
    st.write("The app stores your shared data in OneDrive. Sign in once with the Microsoft account "
             "that owns the shared folder.")
    if provider is None:
        st.error("OneDrive backend is not configured (missing client id).")
        return
    flow = st.session_state.get("device_flow")
    if flow is None:
        if st.button("Start sign-in", type="primary"):
            flow = provider.start_device_flow()
            st.session_state.device_flow = flow
            done = {}
            st.session_state.device_done = done

            def worker():
                try:
                    provider.finish_device_flow(flow)
                    done["ok"] = True
                except Exception as exc:  # shown to the user below
                    done["error"] = str(exc)

            threading.Thread(target=worker, daemon=True).start()
            st.rerun()
        return
    st.info(flow.get("message", ""))
    done = st.session_state.get("device_done", {})
    if done.get("ok"):
        st.success("Signed in.")
        st.session_state.pop("device_flow", None)
        st.rerun()
    elif done.get("error"):
        st.error(done["error"])
        st.session_state.pop("device_flow", None)
    elif st.button("I've finished signing in"):
        st.rerun()
