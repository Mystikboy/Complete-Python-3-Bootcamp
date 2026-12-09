"""Where to find the data folder and how to reach it.

Resolution order (first match wins):
1. Environment variables (``TRACKER_BACKEND``, ``TRACKER_DATA_DIR`` ...)
2. ``secrets`` passed in by the UI (Streamlit ``[tracker]`` secrets section)
3. A small per-machine config file, ``~/.credit_card_tracker.json``, written by
   the Settings page
4. Defaults: a ``user_data`` folder next to the app
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Mapping

APP_DIR = Path(__file__).resolve().parent.parent
LOCAL_CONFIG_PATH = Path(
    os.environ.get("TRACKER_CONFIG_FILE", Path.home() / ".credit_card_tracker.json")
)


@dataclass
class TrackerConfig:
    backend: str = "local"  # local | onedrive
    data_dir: str = str(APP_DIR / "user_data")
    onedrive_client_id: str = ""
    onedrive_folder: str = "CardTracker"
    onedrive_authority: str = "consumers"  # consumers = personal Microsoft accounts
    onedrive_token_cache: str = str(Path.home() / ".credit_card_tracker_msal.json")
    app_password: str = ""  # set when the app is hosted on the internet
    anthropic_model: str = "claude-opus-5-5"


_ENV = {
    "backend": "TRACKER_BACKEND",
    "data_dir": "TRACKER_DATA_DIR",
    "onedrive_client_id": "TRACKER_ONEDRIVE_CLIENT_ID",
    "onedrive_folder": "TRACKER_ONEDRIVE_FOLDER",
    "onedrive_authority": "TRACKER_ONEDRIVE_AUTHORITY",
    "onedrive_token_cache": "TRACKER_ONEDRIVE_TOKEN_CACHE",
    "app_password": "TRACKER_APP_PASSWORD",
    "anthropic_model": "TRACKER_ANTHROPIC_MODEL",
}


def load_config(secrets: Mapping[str, Any] | None = None) -> TrackerConfig:
    cfg = TrackerConfig()
    if LOCAL_CONFIG_PATH.exists():
        try:
            stored = json.loads(LOCAL_CONFIG_PATH.read_text())
            for k, v in stored.items():
                if hasattr(cfg, k) and v not in (None, ""):
                    setattr(cfg, k, v)
        except (OSError, json.JSONDecodeError):
            pass
    for k, v in (secrets or {}).items():
        if hasattr(cfg, k) and v not in (None, ""):
            setattr(cfg, k, str(v))
    for k, env in _ENV.items():
        if os.environ.get(env):
            setattr(cfg, k, os.environ[env])
    return cfg


def save_local_config(cfg: TrackerConfig) -> None:
    data = asdict(cfg)
    data.pop("app_password", None)  # never written to disk by the app
    LOCAL_CONFIG_PATH.write_text(json.dumps(data, indent=2))


def onedrive_folder_candidates() -> list[Path]:
    """Likely OneDrive sync folders on this computer (Windows / macOS / Linux)."""
    home = Path.home()
    found: list[Path] = []
    for env in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        if os.environ.get(env):
            found.append(Path(os.environ[env]))
    found += sorted(home.glob("OneDrive*"))
    cloud = home / "Library" / "CloudStorage"
    if cloud.exists():
        found += sorted(cloud.glob("OneDrive*"))
    seen, unique = set(), []
    for p in found:
        if p.exists() and p not in seen:
            seen.add(p)
            unique.append(p)
    return unique


def build_storage(cfg: TrackerConfig):
    from .storage import LocalFolderStorage, MsalTokenProvider, OneDriveGraphStorage

    if cfg.backend == "onedrive":
        if not cfg.onedrive_client_id:
            raise ValueError("OneDrive backend needs TRACKER_ONEDRIVE_CLIENT_ID (see README).")
        provider = MsalTokenProvider(
            cfg.onedrive_client_id, cfg.onedrive_token_cache, cfg.onedrive_authority
        )
        storage = OneDriveGraphStorage(cfg.onedrive_folder, provider)
        storage.token_provider_obj = provider  # type: ignore[attr-defined]
        return storage
    return LocalFolderStorage(cfg.data_dir)
