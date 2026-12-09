"""Typed access to the shared data folder."""

from __future__ import annotations

import copy
from typing import Any, TypeVar

from .models import (
    DEFAULT_SETTINGS,
    FeeEvent,
    MerchantMapping,
    Record,
    Transaction,
    WalletCard,
    now_iso,
)
from .storage import Storage

T = TypeVar("T", bound=Record)

COLLECTIONS: dict[type, str] = {
    Transaction: "transactions",
    WalletCard: "wallet",
    FeeEvent: "fee_events",
    MerchantMapping: "merchant_mcc",
}


class Repository:
    def __init__(self, storage: Storage):
        self.storage = storage
        self._cache: dict[str, list[dict[str, Any]]] = {}

    # ---- low level -------------------------------------------------------
    def _records(self, name: str) -> list[dict[str, Any]]:
        if name not in self._cache:
            self._cache[name] = self.storage.load(name)
        return self._cache[name]

    def refresh(self) -> None:
        self._cache.clear()

    def _save(self, name: str, changed: list[dict[str, Any]]) -> None:
        self._cache[name] = self.storage.save(name, changed)

    # ---- typed collections ------------------------------------------------
    def all(self, cls: type[T], include_deleted: bool = False) -> list[T]:
        out = []
        for rec in self._records(COLLECTIONS[cls]):
            if rec.get("deleted") and not include_deleted:
                continue
            out.append(cls.from_dict(rec))
        return out

    def transactions(self) -> list[Transaction]:
        return sorted(self.all(Transaction), key=lambda t: (t.txn_date, t.created_at))

    def wallet(self, active_only: bool = False) -> list[WalletCard]:
        cards = self.all(WalletCard)
        return [c for c in cards if c.active] if active_only else cards

    def fee_events(self) -> list[FeeEvent]:
        return self.all(FeeEvent)

    def merchant_mappings(self) -> list[MerchantMapping]:
        return self.all(MerchantMapping)

    def upsert(self, obj: Record) -> None:
        obj.touch()
        self._save(COLLECTIONS[type(obj)], [obj.to_dict()])

    def upsert_many(self, objs: list[Record]) -> None:
        if not objs:
            return
        for o in objs:
            o.touch()
        self._save(COLLECTIONS[type(objs[0])], [o.to_dict() for o in objs])

    def delete(self, obj: Record) -> None:
        obj.deleted = True  # type: ignore[attr-defined]
        self.upsert(obj)

    # ---- settings (single record) ------------------------------------------
    def settings(self) -> dict[str, Any]:
        recs = [r for r in self._records("settings") if r.get("id") == "settings"]
        merged = copy.deepcopy(DEFAULT_SETTINGS)
        if recs:
            merged.update(recs[0])
        return merged

    def save_settings(self, values: dict[str, Any]) -> None:
        data = self.settings()
        data.update(values)
        data["id"] = "settings"
        data["updated_at"] = now_iso()
        self._save("settings", [data])

    # ---- keyed documents (card overrides, T&C snapshots) --------------------
    def documents(self, name: str) -> dict[str, dict[str, Any]]:
        return {r["id"]: r for r in self._records(name) if not r.get("deleted")}

    def save_document(self, name: str, doc_id: str, data: dict[str, Any]) -> None:
        rec = dict(data)
        rec["id"] = doc_id
        rec["updated_at"] = now_iso()
        rec.setdefault("deleted", False)
        self._save(name, [rec])

    def delete_document(self, name: str, doc_id: str) -> None:
        self._save(name, [{"id": doc_id, "deleted": True, "updated_at": now_iso()}])

    def card_overrides(self) -> dict[str, dict[str, Any]]:
        return {k: v.get("card", {}) for k, v in self.documents("card_overrides").items()}

    # ---- export ------------------------------------------------------------
    def export_all(self) -> dict[str, list[dict[str, Any]]]:
        names = list(COLLECTIONS.values()) + ["settings", "card_overrides", "tnc_snapshots"]
        return {n: self.storage.load(n) for n in names}

    def import_all(self, payload: dict[str, list[dict[str, Any]]]) -> None:
        for name, records in payload.items():
            if records:
                self._save(name, records)
