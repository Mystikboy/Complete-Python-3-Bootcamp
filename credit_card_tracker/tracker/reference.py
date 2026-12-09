"""Reference data: MCC table, card terms, bank posting profiles, categories."""

from __future__ import annotations

import copy
import csv
import functools
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Iterable, Protocol

import yaml

DATA_DIR = Path(__file__).resolve().parent / "data"

PERIODS = ("calendar_month", "statement_month", "calendar_quarter", "card_year", "calendar_year")


class PurchaseLike(Protocol):
    amount: float
    merchant: str
    mcc: str
    channel: str
    foreign_currency: bool


# --------------------------------------------------------------------------
# MCC codes
# --------------------------------------------------------------------------
def normalise_mcc(value: Any) -> str:
    s = str(value or "").strip()
    if not s:
        return ""
    if not s.isdigit() or len(s) > 4:
        raise ValueError(f"MCC must be up to 4 digits, got {value!r}")
    return s.zfill(4)


@functools.lru_cache(maxsize=1)
def mcc_table() -> dict[str, dict[str, str]]:
    out = {}
    with open(DATA_DIR / "mcc_codes.csv", newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            out[row["mcc"]] = {"description": row["description"], "range": row["range"]}
    return out


def mcc_description(mcc: str) -> str:
    if not mcc:
        return "Unknown"
    info = mcc_table().get(mcc)
    if info:
        return info["description"]
    n = int(mcc)
    if 3000 <= n <= 3350:
        return "Airline"
    if 3351 <= n <= 3500:
        return "Car rental"
    if 3501 <= n <= 3999:
        return "Hotel / lodging"
    return "Unlisted MCC"


class CodeSet:
    """A set of MCCs written as single codes and ranges, e.g. ["5311", "3000-3350"]."""

    def __init__(self, items: Iterable[str] = ()):
        self.items = [str(i) for i in items]
        self.ranges: list[tuple[int, int]] = []
        for item in self.items:
            if "-" in item:
                a, b = item.split("-", 1)
                self.ranges.append((int(a), int(b)))
            else:
                n = int(item)
                self.ranges.append((n, n))

    def __contains__(self, mcc: object) -> bool:
        if not mcc:
            return False
        n = int(str(mcc))
        return any(a <= n <= b for a, b in self.ranges)

    def __bool__(self) -> bool:
        return bool(self.ranges)

    def __repr__(self) -> str:
        return f"CodeSet({self.items})"


# --------------------------------------------------------------------------
# Card terms
# --------------------------------------------------------------------------
@dataclass
class CapSpec:
    amount: float
    period: str
    unit: str = "spend"  # spend | reward
    group: str = ""


@dataclass
class MinSpec:
    amount: float
    period: str
    scope: str = "rule"  # rule | group | card


@dataclass
class MonthlyFee:
    """A fee charged each calendar month unless the card is used enough."""

    amount: float
    waive_txns: int = 0  # waived with at least this many transactions...
    waive_spend: float = 0.0  # ...or at least this much spend in the calendar month
    free_months: int = 0  # waived automatically for this many months after approval


@dataclass
class Clause:
    mccs: CodeSet | None = None
    exclude_mccs: CodeSet | None = None
    channels: set[str] | None = None
    foreign_currency: bool | None = None
    exclude_merchants: list[str] = field(default_factory=list)

    def matches(self, p: PurchaseLike) -> bool:
        if self.mccs is not None and p.mcc not in self.mccs:
            return False
        if self.exclude_mccs is not None and p.mcc in self.exclude_mccs:
            return False
        if self.channels is not None and p.channel not in self.channels:
            return False
        if self.foreign_currency is not None and bool(p.foreign_currency) != self.foreign_currency:
            return False
        name = (p.merchant or "").lower()
        if any(m in name for m in self.exclude_merchants):
            return False
        return True


@dataclass
class BonusRule:
    id: str
    label: str
    rate: float
    clauses: list[Clause]
    cap: CapSpec | None = None
    min_spend: MinSpec | None = None
    requires_selection: str | None = None

    @property
    def group(self) -> str:
        return self.cap.group if self.cap and self.cap.group else self.id

    def matches(self, p: PurchaseLike) -> bool:
        return any(c.matches(p) for c in self.clauses)


@dataclass
class CardTerms:
    id: str
    name: str
    issuer: str
    bank: str
    network: str
    reward_type: str
    annual_fee: float | None
    first_year_free: bool
    fcy_fee_pct: float
    window_basis: str
    window_grace_days: int
    base_rate: float
    base_block: float
    fcy_base_rate: float | None
    bonuses: list[BonusRule]
    exclusions: CodeSet
    min_spend: MinSpec | None
    selectable_categories: list[str]
    max_selections: int
    notes: str
    sources: list[str]
    last_verified: date | None
    confidence: str
    raw: dict[str, Any]
    overridden: bool = False
    card_type: str = "credit"  # credit | debit (no statement to pay, no annual fee)
    monthly_fee: MonthlyFee | None = None

    @property
    def unit(self) -> str:
        return {"miles": "miles", "cashback": "$", "points": "pts"}.get(self.reward_type, "")

    def rate_label(self, rate: float) -> str:
        if self.reward_type == "cashback":
            return f"{rate * 100:.2f}%".replace(".00%", "%")
        suffix = "mpd" if self.reward_type == "miles" else "pts/$"
        return f"{rate:g} {suffix}"

    def is_excluded(self, mcc: str) -> bool:
        return bool(mcc) and mcc in self.exclusions

    def candidates(self, p: PurchaseLike, selections: Iterable[str] = ()) -> list[BonusRule]:
        """Every bonus rule that matches, in catalog order (empty if the MCC is excluded).

        The first one whose minimum spend is met applies, so a card with spend
        tiers lists its top tier first and the lower tiers after it.
        """
        if self.is_excluded(p.mcc):
            return []
        chosen = set(selections or ())
        return [r for r in self.bonuses
                if not (r.requires_selection and r.requires_selection not in chosen) and r.matches(p)]

    def classify(self, p: PurchaseLike, selections: Iterable[str] = ()) -> tuple[str, BonusRule | None]:
        """Return ("excluded"|"bonus"|"base", first matching rule)."""
        if self.is_excluded(p.mcc):
            return "excluded", None
        cands = self.candidates(p, selections)
        return ("bonus", cands[0]) if cands else ("base", None)

    def base_rate_for(self, p: PurchaseLike) -> float:
        if p.foreign_currency and self.fcy_base_rate is not None:
            return self.fcy_base_rate
        return self.base_rate

    def earn(self, amount: float, rate: float) -> float:
        """Reward for ``amount`` at ``rate`` with the card's block rounding."""
        sign = -1 if amount < 0 else 1
        amt = abs(amount)
        if self.reward_type == "cashback" and self.base_block <= 1:
            return sign * round(amt * rate, 2)
        block = self.base_block or 1
        blocks = int(amt // block + 1e-9)
        return sign * blocks * block * rate


def _expand(items: Iterable[Any], sets: dict[str, list[str]]) -> list[str]:
    out: list[str] = []
    for item in items or []:
        s = str(item).strip()
        if s.startswith("@"):
            name = s[1:]
            if name not in sets:
                raise ValueError(f"Unknown exclusion set @{name}")
            out.extend(_expand(sets[name], sets))
        else:
            out.append(s)
    return out


def _parse_clause(raw: dict[str, Any], sets: dict[str, list[str]]) -> Clause:
    return Clause(
        mccs=CodeSet(_expand(raw["mccs"], sets)) if "mccs" in raw else None,
        exclude_mccs=CodeSet(_expand(raw["exclude_mccs"], sets)) if "exclude_mccs" in raw else None,
        channels=set(raw["channels"]) if "channels" in raw else None,
        foreign_currency=raw.get("foreign_currency"),
        exclude_merchants=[m.lower() for m in raw.get("exclude_merchants", [])],
    )


def _parse_cap(raw: dict[str, Any] | None, default_group: str) -> CapSpec | None:
    if not raw:
        return None
    cap = CapSpec(
        amount=float(raw["amount"]),
        period=raw.get("period", "calendar_month"),
        unit=raw.get("unit", "spend"),
        group=raw.get("group") or default_group,
    )
    if cap.period not in PERIODS:
        raise ValueError(f"Unknown period {cap.period}")
    return cap


def _parse_min(raw: dict[str, Any] | None) -> MinSpec | None:
    if not raw:
        return None
    spec = MinSpec(float(raw["amount"]), raw.get("period", "calendar_month"), raw.get("scope", "rule"))
    if spec.period not in PERIODS:
        raise ValueError(f"Unknown period {spec.period}")
    return spec


def _parse_monthly_fee(raw: dict[str, Any] | None) -> MonthlyFee | None:
    if not raw:
        return None
    return MonthlyFee(
        amount=float(raw["amount"]),
        waive_txns=int(raw.get("waive_txns", 0) or 0),
        waive_spend=float(raw.get("waive_spend", 0) or 0),
        free_months=int(raw.get("free_months", 0) or 0),
    )


def parse_card(card_id: str, raw: dict[str, Any], sets: dict[str, list[str]]) -> CardTerms:
    base = raw.get("base") or {}
    bonuses = []
    for b in raw.get("bonuses") or []:
        clauses_raw = (b.get("match") or {}).get("any") or [{}]
        bonuses.append(
            BonusRule(
                id=b["id"],
                label=b.get("label", b["id"]),
                rate=float(b["rate"]),
                clauses=[_parse_clause(c, sets) for c in clauses_raw],
                cap=_parse_cap(b.get("cap"), b["id"]),
                min_spend=_parse_min(b.get("min_spend")),
                requires_selection=b.get("requires_selection"),
            )
        )
    lv = raw.get("last_verified")
    if lv and not isinstance(lv, date):
        lv = date.fromisoformat(str(lv))
    fee = raw.get("annual_fee")
    basis = raw.get("window_basis", "posting_date")
    if basis not in ("posting_date", "transaction_date"):
        raise ValueError(f"{card_id}: window_basis must be posting_date or transaction_date")
    card_type = raw.get("card_type", "credit") or "credit"
    if card_type not in ("credit", "debit"):
        raise ValueError(f"{card_id}: card_type must be credit or debit")
    return CardTerms(
        id=card_id,
        name=raw.get("name", card_id),
        issuer=raw.get("issuer", ""),
        bank=raw.get("bank", "default") or "default",
        network=raw.get("network", ""),
        reward_type=raw.get("reward_type", "miles"),
        annual_fee=None if fee is None else float(fee),
        first_year_free=bool(raw.get("first_year_free", False)),
        fcy_fee_pct=float(raw.get("fcy_fee_pct", 3.25)),
        window_basis=basis,
        window_grace_days=int(raw.get("window_grace_days", 0) or 0),
        base_rate=float(base.get("rate", 0)),
        base_block=float(base.get("block", 1)),
        fcy_base_rate=None if raw.get("fcy_base_rate") is None else float(raw["fcy_base_rate"]),
        bonuses=bonuses,
        exclusions=CodeSet(_expand(raw.get("exclusions", []), sets)),
        min_spend=_parse_min(raw.get("min_spend")),
        selectable_categories=list(raw.get("selectable_categories") or []),
        max_selections=int(raw.get("max_selections", 0) or 0),
        notes=str(raw.get("notes", "") or "").strip(),
        sources=list(raw.get("sources") or []),
        last_verified=lv,
        confidence=raw.get("confidence", "low"),
        raw=raw,
        card_type=card_type,
        monthly_fee=_parse_monthly_fee(raw.get("monthly_fee")),
    )


@functools.lru_cache(maxsize=1)
def _catalog_yaml() -> dict[str, Any]:
    with open(DATA_DIR / "cards.yaml", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def catalog_raw() -> dict[str, Any]:
    return copy.deepcopy(_catalog_yaml())


def load_catalog(overrides: dict[str, dict[str, Any]] | None = None) -> dict[str, CardTerms]:
    """Catalog cards, with user overrides (from the shared data folder) applied.

    An override is a full card definition (same shape as cards.yaml); it may
    also define a brand-new card id.
    """
    doc = catalog_raw()
    sets = doc.get("exclusion_sets", {})
    raw_cards: dict[str, dict[str, Any]] = doc.get("cards", {})
    overridden = set()
    for cid, card in (overrides or {}).items():
        if card:
            raw_cards[cid] = card
            overridden.add(cid)
    out = {}
    for cid, raw in raw_cards.items():
        terms = parse_card(cid, raw, sets)
        terms.overridden = cid in overridden
        out[cid] = terms
    return out


def validate_card_yaml(card_id: str, text: str) -> CardTerms:
    """Parse a card definition typed by the user; raises ValueError if invalid."""
    try:
        raw = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ValueError(f"Not valid YAML: {exc}") from exc
    if not isinstance(raw, dict):
        raise ValueError("The card definition must be a mapping (key: value lines).")
    try:
        return parse_card(card_id, raw, catalog_raw().get("exclusion_sets", {}))
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"Card definition problem: {exc}") from exc


# --------------------------------------------------------------------------
# Banks, merchants, categories
# --------------------------------------------------------------------------
@functools.lru_cache(maxsize=1)
def bank_profiles() -> dict[str, dict[str, Any]]:
    with open(DATA_DIR / "banks.yaml", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def bank_profile(bank: str) -> dict[str, Any]:
    profiles = bank_profiles()
    merged = copy.deepcopy(profiles["default"])
    merged.update(profiles.get(bank, {}))
    return merged


@functools.lru_cache(maxsize=1)
def merchant_hints() -> list[dict[str, Any]]:
    with open(DATA_DIR / "merchants.yaml", encoding="utf-8") as fh:
        return yaml.safe_load(fh)["merchants"]


@functools.lru_cache(maxsize=1)
def _categories() -> tuple[list[tuple[str, CodeSet]], str]:
    with open(DATA_DIR / "categories.yaml", encoding="utf-8") as fh:
        doc = yaml.safe_load(fh)
    return [(c["name"], CodeSet(c["mccs"])) for c in doc["categories"]], doc.get("default", "Other")


def category_for_mcc(mcc: str) -> str:
    cats, default = _categories()
    for name, codes in cats:
        if mcc in codes:
            return name
    return default


def category_names() -> list[str]:
    cats, default = _categories()
    return [c for c, _ in cats] + [default]
