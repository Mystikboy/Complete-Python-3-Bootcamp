"""Posting-date estimates.

A card transaction shows up on the bank's books ("posts") a few business days
after you buy. For cards whose caps and minimums run on *posting* date, a
purchase near the end of a cycle can land in the next cycle. This module:

* counts business days (weekends + the country's public holidays excluded),
* starts from bank-level lag estimates (data/banks.yaml),
* switches to lags measured from YOUR posted transactions once there are
  enough of them (per card, then per bank), and
* reports a typical (p50) and a late (p90) posting date so the UI can warn
  when a purchase might slip into the next window.
"""

from __future__ import annotations

import functools
import math
import statistics
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Iterable

from .models import Transaction, WalletCard
from .reference import bank_profile

MIN_SAMPLES = 5


@functools.lru_cache(maxsize=64)
def _holidays(country: str, year: int) -> frozenset[date]:
    try:
        import holidays as hol

        return frozenset(hol.country_holidays(country, years=year).keys())
    except Exception:  # unknown country code or package missing
        return frozenset()


def is_business_day(d: date, country: str = "SG", saturday: bool = False) -> bool:
    if d.weekday() == 6 or (d.weekday() == 5 and not saturday):
        return False
    return d not in _holidays(country, d.year)


def add_business_days(d: date, n: int, country: str = "SG", saturday: bool = False) -> date:
    """Date that is ``n`` business days after ``d`` (n=0 -> next business day if d isn't one)."""
    cur = d
    if n <= 0:
        while not is_business_day(cur, country, saturday):
            cur += timedelta(days=1)
        return cur
    added = 0
    while added < n:
        cur += timedelta(days=1)
        if is_business_day(cur, country, saturday):
            added += 1
    return cur


def business_days_between(start: date, end: date, country: str = "SG", saturday: bool = False) -> int:
    """Business days after ``start`` up to and including ``end`` (0 if same day)."""
    if end <= start:
        return 0
    count, cur = 0, start
    while cur < end:
        cur += timedelta(days=1)
        if is_business_day(cur, country, saturday):
            count += 1
    return count


def channel_group(channel: str, foreign: bool) -> str:
    if foreign:
        return "foreign"
    if channel in ("online", "online_mobile_wallet", "recurring"):
        return "online"
    return "local"


@dataclass
class LagEstimate:
    p50: int
    p90: int
    source: str  # "your history (card)", "your history (bank)", "bank estimate"
    samples: int


@dataclass
class PostingEstimate:
    txn_date: date
    typical: date  # p50
    late: date  # p90
    lag: LagEstimate
    actual: date | None = None

    @property
    def best(self) -> date:
        return self.actual or self.typical


def _percentile(values: list[int], pct: float) -> int:
    ordered = sorted(values)
    k = max(0, math.ceil(pct * len(ordered)) - 1)
    return ordered[k]


class PostingEstimator:
    def __init__(
        self,
        wallet: Iterable[WalletCard],
        transactions: Iterable[Transaction],
        bank_of_card: dict[str, str],
        country: str = "SG",
    ):
        self.country = country
        self.bank_of_card = bank_of_card  # wallet card id -> bank code
        self._by_card: dict[tuple[str, str], list[int]] = {}
        self._by_bank: dict[tuple[str, str], list[int]] = {}
        self._wallet = {c.id: c for c in wallet}
        for t in transactions:
            if t.status != "posted" or not t.posted_date or not t.card_id or t.amount <= 0:
                continue
            bank = bank_of_card.get(t.card_id, "default")
            sat = bool(bank_profile(bank).get("posts_on_saturday"))
            lag = business_days_between(t.txn_date, t.posted_date, country, sat)
            if lag > 30:  # data-entry mistake; ignore
                continue
            grp = channel_group(t.channel, t.foreign_currency)
            self._by_card.setdefault((t.card_id, grp), []).append(lag)
            self._by_bank.setdefault((bank, grp), []).append(lag)

    def lag(self, card_id: str, channel: str, foreign: bool) -> LagEstimate:
        grp = channel_group(channel, foreign)
        bank = self.bank_of_card.get(card_id, "default")
        for key, store, label in (
            ((card_id, grp), self._by_card, "your history (this card)"),
            ((bank, grp), self._by_bank, "your history (this bank)"),
        ):
            samples = store.get(key, [])
            if len(samples) >= MIN_SAMPLES:
                p50 = int(round(statistics.median(samples)))
                p90 = max(p50, _percentile(samples, 0.9))
                return LagEstimate(p50, p90, label, len(samples))
        prof = bank_profile(bank)[grp]
        return LagEstimate(int(prof["p50"]), int(prof["p90"]), "bank estimate", 0)

    def estimate(self, card_id: str, txn_date: date, channel: str, foreign: bool) -> PostingEstimate:
        bank = self.bank_of_card.get(card_id, "default")
        sat = bool(bank_profile(bank).get("posts_on_saturday"))
        lag = self.lag(card_id, channel, foreign)
        return PostingEstimate(
            txn_date=txn_date,
            typical=add_business_days(txn_date, lag.p50, self.country, sat),
            late=add_business_days(txn_date, lag.p90, self.country, sat),
            lag=lag,
        )

    def for_transaction(self, t: Transaction) -> PostingEstimate:
        if t.status == "posted" and t.posted_date:
            lag = LagEstimate(0, 0, "actual", 0)
            return PostingEstimate(t.txn_date, t.posted_date, t.posted_date, lag, actual=t.posted_date)
        return self.estimate(t.card_id, t.txn_date, t.channel, t.foreign_currency)
