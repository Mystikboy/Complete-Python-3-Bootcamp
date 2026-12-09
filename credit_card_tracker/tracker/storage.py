"""Where the shared data lives.

Two backends, same interface:

* ``LocalFolderStorage`` - a plain folder of JSON files. Point it at a folder
  inside your OneDrive (shared with your spouse) and OneDrive does the cloud
  sync. Works offline, nothing to register.
* ``OneDriveGraphStorage`` - talks to OneDrive directly through Microsoft
  Graph. Use it when the app runs on a server (e.g. Streamlit Community Cloud)
  so both of you can open it from a phone.

Both backends save by *merging*: ``save(name, changed)`` re-reads the newest
copy of the file, merges the changed records into it by ``id`` (newest
``updated_at`` wins, deletions are tombstones) and writes the result. Two
people saving at nearly the same time therefore keep both sets of changes.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable, Iterable, Protocol

SCHEMA_VERSION = 1


def merge_records(*record_lists: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Union of record lists keyed by ``id``; the newest ``updated_at`` wins."""
    by_id: dict[str, dict[str, Any]] = {}
    for records in record_lists:
        for rec in records or []:
            rid = rec.get("id")
            if not rid:
                continue
            current = by_id.get(rid)
            if current is None or str(rec.get("updated_at", "")) >= str(
                current.get("updated_at", "")
            ):
                by_id[rid] = rec
    return sorted(by_id.values(), key=lambda r: str(r.get("created_at", r.get("id", ""))))


def _json_default(value: Any) -> str:
    # dates arrive inside card definitions typed as YAML (e.g. last_verified: 2026-12-07)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def _encode(name: str, records: list[dict[str, Any]]) -> bytes:
    doc = {"schema": SCHEMA_VERSION, "collection": name, "records": records}
    return json.dumps(doc, indent=1, ensure_ascii=False, sort_keys=True,
                      default=_json_default).encode("utf-8")


def _decode(raw: bytes | str | None) -> list[dict[str, Any]]:
    if not raw:
        return []
    doc = json.loads(raw)
    if isinstance(doc, list):  # tolerate a bare list
        return doc
    return list(doc.get("records", []))


class Storage(Protocol):
    def load(self, name: str) -> list[dict[str, Any]]: ...

    def save(self, name: str, changed: list[dict[str, Any]]) -> list[dict[str, Any]]: ...

    def describe(self) -> str: ...


class StorageError(RuntimeError):
    pass


class LocalFolderStorage:
    """JSON files in a folder (e.g. a shared OneDrive folder)."""

    LOCK_STALE_SECONDS = 15

    def __init__(self, folder: str | os.PathLike[str]):
        self.folder = Path(folder).expanduser()
        self.folder.mkdir(parents=True, exist_ok=True)

    def describe(self) -> str:
        return f"Local folder: {self.folder}"

    def _path(self, name: str) -> Path:
        return self.folder / f"{name}.json"

    def _conflict_copies(self, name: str) -> list[Path]:
        """OneDrive / Dropbox conflict copies, e.g. ``transactions-LAPTOP-1.json``
        or ``transactions (1).json``. They are merged in, then archived."""
        pattern = re.compile(rf"^{re.escape(name)}(-.+| \(\d+\)| \(.+conflict.*\))\.json$", re.I)
        return [p for p in self.folder.glob(f"{name}*.json") if pattern.match(p.name)]

    def _read_file(self, path: Path) -> list[dict[str, Any]]:
        try:
            return _decode(path.read_bytes())
        except FileNotFoundError:
            return []
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise StorageError(f"{path} is not valid JSON ({exc}). Fix or remove it.") from exc

    def load(self, name: str) -> list[dict[str, Any]]:
        lists = [self._read_file(self._path(name))]
        lists += [self._read_file(p) for p in self._conflict_copies(name)]
        return merge_records(*lists)

    def version(self, name: str) -> float:
        """Cheap change detector (newest mtime of the file and its conflict copies)."""
        paths = [self._path(name), *self._conflict_copies(name)]
        return max((p.stat().st_mtime for p in paths if p.exists()), default=0.0)

    def _acquire_lock(self, name: str) -> Path:
        lock = self.folder / f".{name}.lock"
        deadline = time.time() + 5
        while True:
            try:
                fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.close(fd)
                return lock
            except FileExistsError:
                try:
                    if time.time() - lock.stat().st_mtime > self.LOCK_STALE_SECONDS:
                        lock.unlink(missing_ok=True)
                        continue
                except FileNotFoundError:
                    continue
                if time.time() > deadline:
                    lock.unlink(missing_ok=True)  # give up waiting on an abandoned lock
                    continue
                time.sleep(0.05)

    def save(self, name: str, changed: list[dict[str, Any]]) -> list[dict[str, Any]]:
        lock = self._acquire_lock(name)
        try:
            copies = self._conflict_copies(name)
            merged = merge_records(
                self._read_file(self._path(name)),
                *[self._read_file(p) for p in copies],
                changed,
            )
            fd, tmp = tempfile.mkstemp(dir=self.folder, prefix=f".{name}.", suffix=".tmp")
            with os.fdopen(fd, "wb") as fh:
                fh.write(_encode(name, merged))
            os.replace(tmp, self._path(name))
            if copies:
                archive = self.folder / "_merged_conflict_copies"
                archive.mkdir(exist_ok=True)
                for p in copies:
                    os.replace(p, archive / f"{int(time.time())}-{p.name}")
            return merged
        finally:
            lock.unlink(missing_ok=True)


class NeedsLogin(StorageError):
    """Raised when OneDrive needs an interactive (device code) sign-in."""


class MsalTokenProvider:
    """Delegated Microsoft Graph token via MSAL, with a file-backed token cache.

    Register a free app in the Microsoft Entra admin centre ("Personal Microsoft
    accounts" supported, public client flows enabled, delegated permission
    ``Files.ReadWrite``) and pass its client id. The first sign-in uses the
    device-code flow; afterwards the refresh token in the cache is used.
    """

    SCOPES = ["Files.ReadWrite"]

    def __init__(self, client_id: str, cache_path: str, authority: str = "consumers"):
        import msal  # optional dependency, only needed for this backend

        self._msal = msal
        self.cache_path = Path(cache_path).expanduser()
        self.cache = msal.SerializableTokenCache()
        if self.cache_path.exists():
            self.cache.deserialize(self.cache_path.read_text())
        elif os.environ.get("TRACKER_ONEDRIVE_TOKEN_CACHE_JSON"):
            # Lets a hosted deployment start from a cache created on a laptop.
            self.cache.deserialize(os.environ["TRACKER_ONEDRIVE_TOKEN_CACHE_JSON"])
        self.app = msal.PublicClientApplication(
            client_id,
            authority=f"https://login.microsoftonline.com/{authority}",
            token_cache=self.cache,
        )

    def _persist(self) -> None:
        if self.cache.has_state_changed:
            try:
                self.cache_path.parent.mkdir(parents=True, exist_ok=True)
                self.cache_path.write_text(self.cache.serialize())
                os.chmod(self.cache_path, 0o600)
            except OSError:
                pass  # read-only host: token still works for this process

    def __call__(self) -> str:
        accounts = self.app.get_accounts()
        result = self.app.acquire_token_silent(self.SCOPES, account=accounts[0]) if accounts else None
        if not result or "access_token" not in result:
            raise NeedsLogin("Sign in to OneDrive (device code) from the Settings page.")
        self._persist()
        return result["access_token"]

    def start_device_flow(self) -> dict[str, Any]:
        flow = self.app.initiate_device_flow(scopes=self.SCOPES)
        if "user_code" not in flow:
            raise StorageError(f"Could not start sign-in: {flow.get('error_description', flow)}")
        return flow

    def finish_device_flow(self, flow: dict[str, Any]) -> None:
        result = self.app.acquire_token_by_device_flow(flow)  # blocks until done/expired
        if "access_token" not in result:
            raise StorageError(f"Sign-in failed: {result.get('error_description', result)}")
        self._persist()


class OneDriveGraphStorage:
    """JSON files in a OneDrive folder, read/written through Microsoft Graph."""

    GRAPH = "https://graph.microsoft.com/v1.0"
    MAX_RETRIES = 4

    def __init__(
        self,
        folder: str,
        token_provider: Callable[[], str],
        session: Any | None = None,
    ):
        import requests

        self.folder = folder.strip("/")
        self.token_provider = token_provider
        self.session = session or requests.Session()
        self._cache: dict[str, tuple[str, list[dict[str, Any]]]] = {}

    def describe(self) -> str:
        return f"OneDrive (Microsoft Graph): /{self.folder}"

    def _item_url(self, name: str) -> str:
        return f"{self.GRAPH}/me/drive/root:/{self.folder}/{name}.json"

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        h = {"Authorization": f"Bearer {self.token_provider()}"}
        if extra:
            h.update(extra)
        return h

    def _fetch(self, name: str) -> tuple[str | None, list[dict[str, Any]]]:
        meta = self.session.get(self._item_url(name), headers=self._headers(), timeout=30)
        if meta.status_code == 404:
            return None, []
        if meta.status_code >= 400:
            raise StorageError(f"OneDrive read failed ({meta.status_code}): {meta.text[:200]}")
        info = meta.json()
        etag = info.get("eTag") or info.get("@odata.etag")
        cached = self._cache.get(name)
        if cached and cached[0] == etag:
            return etag, cached[1]
        content = self.session.get(
            self._item_url(name) + ":/content", headers=self._headers(), timeout=60
        )
        if content.status_code >= 400:
            raise StorageError(f"OneDrive download failed ({content.status_code})")
        records = _decode(content.content)
        self._cache[name] = (etag, records)
        return etag, records

    def load(self, name: str) -> list[dict[str, Any]]:
        return self._fetch(name)[1]

    def save(self, name: str, changed: list[dict[str, Any]]) -> list[dict[str, Any]]:
        for attempt in range(self.MAX_RETRIES):
            etag, current = self._fetch(name)
            merged = merge_records(current, changed)
            extra = {"Content-Type": "application/json"}
            if etag:
                extra["If-Match"] = etag
            resp = self.session.put(
                self._item_url(name) + ":/content",
                headers=self._headers(extra),
                data=_encode(name, merged),
                timeout=60,
            )
            if resp.status_code in (409, 412):  # someone saved in between: re-merge
                self._cache.pop(name, None)
                time.sleep(0.3 * (attempt + 1))
                continue
            if resp.status_code >= 400:
                raise StorageError(f"OneDrive write failed ({resp.status_code}): {resp.text[:200]}")
            new_etag = resp.json().get("eTag")
            self._cache[name] = (new_etag, merged)
            return merged
        raise StorageError("OneDrive kept reporting concurrent edits; try again.")
