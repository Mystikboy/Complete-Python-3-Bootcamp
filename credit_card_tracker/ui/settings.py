"""Household settings, where the data lives, backups."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import streamlit as st

from tracker.ai_lookup import ai_available
from tracker.config import LOCAL_CONFIG_PATH, onedrive_folder_candidates, save_local_config
from tracker.repository import Repository
from tracker.storage import LocalFolderStorage

from .common import repo


def page() -> None:
    st.title("Settings")
    _household()
    _storage()
    _backup()
    ok, why = ai_available()
    st.subheader("AI merchant lookup (optional)")
    st.write("Enabled." if ok else why)


def _household() -> None:
    s = repo().settings()
    st.subheader("Household")
    with st.form("household"):
        users = st.text_input("People (comma separated)", value=", ".join(s.get("users", [])),
                              help="Used for 'spent by', card holders and the 'who's using the app' switch.")
        a, b, c = st.columns(3)
        mile = a.number_input("Value of 1 mile (S$)", min_value=0.0, value=float(s["mile_value"]), step=0.001, format="%.3f")
        point = b.number_input("Value of 1 point (S$)", min_value=0.0, value=float(s["point_value"]), step=0.001, format="%.3f")
        country = c.text_input("Public-holiday calendar (country code)", value=s.get("country", "SG"),
                               help="Used to skip holidays when estimating posting dates, e.g. SG, MY, AU, HK.")
        d, e, f = st.columns(3)
        af = d.number_input("Annual-fee reminder (days ahead)", 1, 120, value=int(s["af_alert_days"]))
        pay = e.number_input("Payment reminder (days ahead)", 1, 30, value=int(s["payment_alert_days"]))
        stale = f.number_input("Flag card terms older than (days)", 7, 365, value=int(s["stale_terms_days"]))
        if st.form_submit_button("Save", type="primary"):
            people = [u.strip() for u in users.split(",") if u.strip()] or ["Me"]
            repo().save_settings({"users": people, "mile_value": mile, "point_value": point,
                                  "country": country.strip().upper() or "SG", "af_alert_days": af,
                                  "payment_alert_days": pay, "stale_terms_days": stale})
            st.toast("Saved for the household.")
            st.rerun()


def _storage() -> None:
    cfg = st.session_state.cfg
    st.subheader("Where the data lives")
    st.write(f"Currently: **{st.session_state.storage.describe()}**")
    if cfg.backend == "onedrive":
        st.caption("Set via TRACKER_* environment variables / secrets (see README).")
        return
    st.markdown(
        "To share with your spouse: create a folder in OneDrive (e.g. `OneDrive/CardTracker`), share it with "
        "them with **edit** access, and have them choose *Add shortcut to My files* so it syncs to their "
        "computer too. Then both of you point the app at that folder here."
    )
    cands = onedrive_folder_candidates()
    if cands:
        st.caption("OneDrive folders found on this computer: " + " · ".join(f"`{c}`" for c in cands))
        default = str(cands[0] / "CardTracker")
    else:
        default = cfg.data_dir
    new_dir = st.text_input("Data folder", value=cfg.data_dir if cfg.data_dir else default,
                            placeholder=default)
    copy = st.checkbox("Copy the current data into the new folder", value=True)
    if st.button("Use this folder"):
        target = Path(new_dir).expanduser()
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            st.error(f"Can't use that folder: {exc}")
            return
        if copy and target.resolve() != Path(cfg.data_dir).expanduser().resolve():
            Repository(LocalFolderStorage(target)).import_all(repo().export_all())
        save_local_config(replace(cfg, data_dir=str(target)))
        st.success(f"Saved to {LOCAL_CONFIG_PATH}. Reloading...")
        st.rerun()


def _backup() -> None:
    st.subheader("Backup")
    data = repo().export_all()
    st.download_button("Download a full backup (JSON)", json.dumps(data, indent=1, default=str),
                       file_name="card-tracker-backup.json", mime="application/json")
    up = st.file_uploader("Restore / merge a backup", type=["json"])
    if up and st.button("Merge this backup into the current data"):
        payload = json.loads(up.getvalue())
        repo().import_all(payload)
        st.success("Merged (records are matched by id; newer edits win).")
