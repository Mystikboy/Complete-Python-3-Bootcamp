"""Data records stored in the shared data folder.

Every record has an ``id``, an ``updated_at`` timestamp and a ``deleted``
tombstone flag. Those three fields are what lets two people edit the same data
folder (for example a shared OneDrive folder) without overwriting each other:
saves are merged record by record, newest ``updated_at`` wins.
"""

from __future__ import annotations

import dataclasses
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any, ClassVar

# How a purchase is made. Card rules match on these values.
CHANNELS = {
    "in_person": "In person (insert / swipe card)",
    "contactless_card": "Contactless - physical card tap",
    "mobile_contactless": "Contactless - Apple/Google/Samsung Pay tap",
    "online": "Online (card details entered)",
    "online_mobile_wallet": "Online / in-app via Apple/Google Pay",
    "recurring": "Recurring / auto-billing",
}

TXN_STATUSES = ("pending", "posted")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def _to_date(value: Any) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def _to_float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    return float(value)


@dataclass
class Record:
    """Base class: (de)serialisation that tolerates unknown / missing keys."""

    DATE_FIELDS: ClassVar[tuple[str, ...]] = ()
    FLOAT_FIELDS: ClassVar[tuple[str, ...]] = ()

    @classmethod
    def from_dict(cls, data: dict[str, Any]):
        names = {f.name for f in dataclasses.fields(cls)}
        kwargs = {k: v for k, v in data.items() if k in names}
        for k in cls.DATE_FIELDS:
            if k in kwargs:
                kwargs[k] = _to_date(kwargs[k])
        for k in cls.FLOAT_FIELDS:
            if k in kwargs:
                kwargs[k] = _to_float(kwargs[k])
        return cls(**kwargs)

    def to_dict(self) -> dict[str, Any]:
        out = {}
        for f in dataclasses.fields(self):
            v = getattr(self, f.name)
            if isinstance(v, date):
                v = v.isoformat()
            out[f.name] = v
        return out

    def touch(self) -> None:
        self.updated_at = now_iso()  # type: ignore[attr-defined]


@dataclass
class Transaction(Record):
    """A purchase (positive amount) or refund (negative amount)."""

    DATE_FIELDS: ClassVar[tuple[str, ...]] = ("txn_date", "posted_date")
    FLOAT_FIELDS: ClassVar[tuple[str, ...]] = ("amount", "original_amount")

    txn_date: date
    amount: float  # in the home currency (SGD by default), after FX conversion
    merchant: str
    card_id: str  # WalletCard.id ("" = cash / not on a card)
    id: str = field(default_factory=new_id)
    mcc: str = ""
    category: str = ""
    channel: str = "in_person"
    foreign_currency: bool = False
    original_currency: str = ""
    original_amount: float | None = None
    spent_by: str = ""
    status: str = "pending"  # pending | posted
    posted_date: date | None = None
    mcc_confirmed: bool = False  # True once the MCC was checked on the statement / bank app
    exclude_from_budget: bool = False
    notes: str = ""
    created_at: str = field(default_factory=now_iso)
    updated_at: str = field(default_factory=now_iso)
    deleted: bool = False


@dataclass
class WalletCard(Record):
    """A card one of you actually holds. Terms come from the catalog entry."""

    DATE_FIELDS: ClassVar[tuple[str, ...]] = (
        "annual_fee_date",
        "approved_date",
        "welcome_deadline",
    )
    FLOAT_FIELDS: ClassVar[tuple[str, ...]] = (
        "annual_fee_amount",
        "credit_limit",
        "custom_min_spend",
        "custom_max_spend",
        "welcome_min_spend",
    )

    catalog_id: str
    nickname: str
    id: str = field(default_factory=new_id)
    holder: str = ""
    last4: str = ""
    statement_day: int = 1  # day of month the statement is generated (cycle closes)
    payment_due_days: int | None = None  # days after statement date; None = bank default
    annual_fee_date: date | None = None  # next date the annual fee is expected to bill
    annual_fee_amount: float | None = None  # overrides catalog fee if set
    approved_date: date | None = None
    credit_limit: float | None = None
    selected_categories: list[str] = field(default_factory=list)  # e.g. UOB Lady's picks
    custom_min_spend: float | None = None  # your own target per spend window
    custom_max_spend: float | None = None  # your own ceiling per spend window
    custom_period: str = "statement_month"
    welcome_min_spend: float | None = None
    welcome_deadline: date | None = None
    welcome_reward: str = ""
    active: bool = True
    notes: str = ""
    created_at: str = field(default_factory=now_iso)
    updated_at: str = field(default_factory=now_iso)
    deleted: bool = False


@dataclass
class FeeEvent(Record):
    """Outcome of an annual-fee cycle (waived / paid / cancelled)."""

    DATE_FIELDS: ClassVar[tuple[str, ...]] = ("fee_date", "resolved_on")
    FLOAT_FIELDS: ClassVar[tuple[str, ...]] = ("amount",)

    card_id: str
    fee_date: date
    outcome: str  # waived | paid | paid_for_bonus | cancelled | pending
    id: str = field(default_factory=new_id)
    amount: float | None = None
    resolved_on: date | None = None
    channel: str = ""  # how you asked: phone / chat / app / auto
    notes: str = ""
    created_at: str = field(default_factory=now_iso)
    updated_at: str = field(default_factory=now_iso)
    deleted: bool = False


@dataclass
class MerchantMapping(Record):
    """A merchant -> MCC fact you confirmed (shared with your spouse)."""

    merchant_key: str
    mcc: str
    id: str = field(default_factory=new_id)
    merchant_display: str = ""
    channel: str = ""
    source: str = "confirmed"  # confirmed | ai | manual
    notes: str = ""
    created_at: str = field(default_factory=now_iso)
    updated_at: str = field(default_factory=now_iso)
    deleted: bool = False


DEFAULT_SETTINGS: dict[str, Any] = {
    "id": "settings",
    "home_currency": "SGD",
    "country": "SG",  # public-holiday calendar used for posting-date estimates
    "users": ["Me", "Spouse"],
    "monthly_budget": 4000.0,
    "category_budgets": {
        "Dining": 600.0,
        "Groceries": 700.0,
        "Transport": 300.0,
        "Shopping": 500.0,
        "Bills & Utilities": 400.0,
    },
    "month_overrides": {},  # {"2026-12": 5500.0}
    "mile_value": 0.015,  # value of 1 airline mile in home currency
    "point_value": 0.005,
    "af_alert_days": 30,
    "payment_alert_days": 5,
    "stale_terms_days": 90,
    "cutoff_buffer_days": 2,
    "updated_at": "1970-01-01T00:00:00+00:00",
    "deleted": False,
}
