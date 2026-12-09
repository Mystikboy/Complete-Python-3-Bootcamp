"""Overall and per-category monthly budget tracking."""

from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import date

from .engine import Engine


@dataclass
class BudgetLine:
    name: str
    budget: float
    spent: float
    projected: float

    @property
    def remaining(self) -> float:
        return self.budget - self.spent

    @property
    def pct(self) -> float:
        return 0.0 if self.budget <= 0 else self.spent / self.budget

    @property
    def status(self) -> str:
        if self.budget <= 0:
            return "none"
        if self.spent > self.budget:
            return "over"
        if self.projected > self.budget * 1.02:
            return "trending_over"
        if self.pct >= 0.8:
            return "warn"
        return "ok"


@dataclass
class MonthBudget:
    month: str  # YYYY-MM
    total: BudgetLine
    categories: list[BudgetLine]
    by_person: dict[str, float] = field(default_factory=dict)
    by_card: dict[str, float] = field(default_factory=dict)
    days_elapsed: int = 0
    days_in_month: int = 30

    @property
    def safe_daily_spend(self) -> float:
        days_left = self.days_in_month - self.days_elapsed
        return max(self.total.remaining, 0.0) / days_left if days_left > 0 else 0.0


def month_budget(engine: Engine, month: str | None = None) -> MonthBudget:
    today = engine.today
    month = month or f"{today:%Y-%m}"
    y, m = (int(x) for x in month.split("-"))
    dim = calendar.monthrange(y, m)[1]
    if (y, m) == (today.year, today.month):
        elapsed = today.day
    elif date(y, m, 1) > today:
        elapsed = 0
    else:
        elapsed = dim

    settings = engine.settings
    overall = float(settings.get("month_overrides", {}).get(month, settings.get("monthly_budget", 0)) or 0)
    cat_budgets = {k: float(v or 0) for k, v in (settings.get("category_budgets") or {}).items()}

    txns = [
        t for t in engine.transactions
        if f"{t.txn_date:%Y-%m}" == month and not t.exclude_from_budget
    ]
    by_cat: dict[str, float] = {}
    by_person: dict[str, float] = {}
    by_card: dict[str, float] = {}
    for t in txns:
        cat = engine.category(t)
        by_cat[cat] = by_cat.get(cat, 0.0) + t.amount
        who = t.spent_by or "Unassigned"
        by_person[who] = by_person.get(who, 0.0) + t.amount
        lbl = engine.card_label(t.card_id)
        by_card[lbl] = by_card.get(lbl, 0.0) + t.amount

    def project(spent: float) -> float:
        if elapsed <= 0:
            return spent
        return spent / elapsed * dim if elapsed < dim else spent

    total_spent = sum(by_cat.values())
    lines = [
        BudgetLine(name, cat_budgets.get(name, 0.0), by_cat.get(name, 0.0), project(by_cat.get(name, 0.0)))
        for name in sorted(set(by_cat) | set(cat_budgets), key=lambda n: -by_cat.get(n, 0.0))
    ]
    return MonthBudget(
        month=month,
        total=BudgetLine("Overall", overall, total_spent, project(total_spent)),
        categories=lines,
        by_person=by_person,
        by_card=by_card,
        days_elapsed=elapsed,
        days_in_month=dim,
    )


def monthly_history(engine: Engine, months: int = 12) -> list[tuple[str, float, float]]:
    """[(YYYY-MM, spent, budget)] for the last ``months`` months, oldest first."""
    out = []
    y, m = engine.today.year, engine.today.month
    for i in range(months - 1, -1, -1):
        idx = y * 12 + (m - 1) - i
        key = f"{idx // 12}-{idx % 12 + 1:02d}"
        mb = month_budget(engine, key)
        out.append((key, mb.total.spent, mb.total.budget))
    return out
