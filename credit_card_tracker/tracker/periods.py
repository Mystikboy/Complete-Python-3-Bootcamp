"""Spend windows: calendar months, statement cycles, quarters, card years."""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, timedelta


@dataclass(frozen=True)
class Period:
    kind: str
    key: str
    start: date
    end: date  # inclusive

    @property
    def label(self) -> str:
        if self.kind == "calendar_month":
            return self.start.strftime("%b %Y")
        if self.start.year == self.end.year:
            return f"{self.start:%d %b} - {self.end:%d %b %Y}"
        return f"{self.start:%d %b %Y} - {self.end:%d %b %Y}"

    def contains(self, d: date) -> bool:
        return self.start <= d <= self.end

    def days_left(self, today: date) -> int:
        return max((self.end - today).days, 0)

    @property
    def length_days(self) -> int:
        return (self.end - self.start).days + 1


def _clamp_day(year: int, month: int, day: int) -> date:
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def _add_months(year: int, month: int, delta: int) -> tuple[int, int]:
    idx = year * 12 + (month - 1) + delta
    return idx // 12, idx % 12 + 1


def statement_close(year: int, month: int, statement_day: int) -> date:
    """Statement date in a given month (clamped to month end, e.g. 31 -> 28 Feb)."""
    return _clamp_day(year, month, statement_day)


def period_for(
    kind: str,
    d: date,
    statement_day: int | None = None,
    anchor: date | None = None,
) -> Period:
    if kind == "calendar_month":
        start = d.replace(day=1)
        end = _clamp_day(d.year, d.month, 31)
        return Period(kind, f"{d:%Y-%m}", start, end)

    if kind == "statement_month":
        sd = int(statement_day or 1)
        close = statement_close(d.year, d.month, sd)
        if d > close:
            y, m = _add_months(d.year, d.month, 1)
            close = statement_close(y, m, sd)
        py, pm = _add_months(close.year, close.month, -1)
        start = statement_close(py, pm, sd) + timedelta(days=1)
        return Period(kind, f"S{close:%Y-%m}", start, close)

    if kind == "calendar_quarter":
        q = (d.month - 1) // 3
        start = date(d.year, q * 3 + 1, 1)
        end = _clamp_day(d.year, q * 3 + 3, 31)
        return Period(kind, f"{d.year}-Q{q + 1}", start, end)

    if kind == "calendar_year":
        return Period(kind, str(d.year), date(d.year, 1, 1), date(d.year, 12, 31))

    if kind == "card_year":
        a = anchor or date(d.year, 1, 1)
        year = d.year
        start = _clamp_day(year, a.month, a.day)
        if d < start:
            year -= 1
            start = _clamp_day(year, a.month, a.day)
        end = _clamp_day(year + 1, a.month, a.day) - timedelta(days=1)
        return Period(kind, f"Y{start:%Y-%m-%d}", start, end)

    raise ValueError(f"Unknown period kind: {kind}")


def next_period(p: Period, statement_day: int | None = None, anchor: date | None = None) -> Period:
    return period_for(p.kind, p.end + timedelta(days=1), statement_day, anchor)


def previous_period(p: Period, statement_day: int | None = None, anchor: date | None = None) -> Period:
    return period_for(p.kind, p.start - timedelta(days=1), statement_day, anchor)


def next_statement_date(today: date, statement_day: int) -> date:
    return period_for("statement_month", today, statement_day).end


def add_years(d: date, years: int) -> date:
    return _clamp_day(d.year + years, d.month, d.day)
