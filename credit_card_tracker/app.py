"""Credit card & budget tracker - Streamlit entry point.

Run:  streamlit run app.py
"""

from __future__ import annotations

import hmac
import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))

from tracker.config import build_storage, load_config  # noqa: E402
from tracker.repository import Repository  # noqa: E402
from tracker.storage import NeedsLogin, StorageError  # noqa: E402
from ui import advisor, budget, cards, dashboard, fees, review, settings, terms, transactions  # noqa: E402
from ui.common import onedrive_login_panel  # noqa: E402

st.set_page_config(page_title="Card & Budget Tracker", page_icon=":credit_card:", layout="wide")


def _secrets() -> dict:
    try:
        return dict(st.secrets.get("tracker", {}))
    except Exception:  # no secrets.toml - normal when running locally
        return {}


cfg = load_config(_secrets())

if cfg.app_password and not st.session_state.get("authed"):
    st.title("Card & Budget Tracker")
    pw = st.text_input("Household password", type="password")
    if pw:
        if hmac.compare_digest(pw, cfg.app_password):
            st.session_state.authed = True
            st.rerun()
        st.error("Wrong password.")
    st.stop()

if "storage" not in st.session_state or st.session_state.get("storage_cfg") != cfg:
    try:
        st.session_state.storage = build_storage(cfg)
        st.session_state.storage_cfg = cfg
    except (ValueError, StorageError, ImportError) as exc:
        st.error(f"Could not open the data store: {exc}")
        st.stop()

repo = Repository(st.session_state.storage)
try:
    household = repo.settings()  # first read: surfaces sign-in / folder problems early
except NeedsLogin:
    st.title("Card & Budget Tracker")
    onedrive_login_panel(st.session_state.storage)
    st.stop()
except StorageError as exc:
    st.error(f"Could not read the data folder: {exc}")
    st.stop()

st.session_state.repo = repo
st.session_state.cfg = cfg

with st.sidebar:
    users = household.get("users") or ["Me"]
    if st.session_state.get("me") not in users:
        # ?me=<name> in the address lets each phone's home-screen icon open as that person
        wanted = st.query_params.get("me")
        st.session_state.me = wanted if wanted in users else users[0]
    st.selectbox("Who's using the app?", users, key="me")
    if st.query_params.get("me") != st.session_state.me:
        st.query_params["me"] = st.session_state.me
    st.caption(st.session_state.storage.describe())
    if st.button("Reload shared data", icon=":material/sync:", width="stretch"):
        st.rerun()

pages = st.navigation(
    {
        "Overview": [
            st.Page(dashboard.page, title="Dashboard", icon=":material/dashboard:", default=True),
            st.Page(advisor.page, title="Which card?", icon=":material/credit_score:", url_path="which-card"),
            st.Page(transactions.page, title="Transactions", icon=":material/receipt_long:", url_path="transactions"),
        ],
        "Plan": [
            st.Page(cards.page, title="Cards & limits", icon=":material/credit_card:", url_path="cards"),
            st.Page(budget.page, title="Budget", icon=":material/savings:", url_path="budget"),
            st.Page(fees.page, title="Fees & payments", icon=":material/event:", url_path="fees"),
        ],
        "Review": [
            st.Page(review.page, title="Card review", icon=":material/insights:", url_path="review"),
            st.Page(terms.page, title="Card terms", icon=":material/gavel:", url_path="terms"),
            st.Page(settings.page, title="Settings", icon=":material/settings:", url_path="settings"),
        ],
    }
)
pages.run()
