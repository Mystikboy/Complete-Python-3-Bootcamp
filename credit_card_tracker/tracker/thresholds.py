"""Min / max spend status for every card in its current spend windows."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from .engine import Engine
from .periods import Period, previous_period


@dataclass
class Threshold:
    card_id: str
    kind: str  # cap | min | custom_min | custom_max | welcome
    label: str
    period: Period
    used: float
    limit: float
    pending: float = 0.0  # part of ``used`` that hasn't posted yet
    at_risk: float = 0.0  # pending spend that could still slip into the next window
    note: str = ""

    @property
    def remaining(self) -> float:
        return self.limit - self.used

    @property
    def pct(self) -> float:
        return 0.0 if self.limit <= 0 else self.used / self.limit

    @property
    def status(self) -> str:
        if self.kind in ("cap", "custom_max"):
            if self.used >= self.limit - 1e-9:
                return "full" if self.kind == "cap" else "over"
            return "warn" if self.pct >= 0.8 else "ok"
        if self.used >= self.limit - 1e-9:
            return "met"
        return "unmet"

    def days_left(self, today: date) -> int:
        return self.period.days_left(today)


def _pending_in(engine: Engine, card_id: str, group: str | None, period: Period, kind: str) -> tuple[float, float]:
    led = engine.ledgers[card_id]
    pending = at_risk = 0.0
    for r in led.results:
        if r.txn.status == "posted" or not period.contains(r.basis):
            continue
        if group is not None and (r.rule is None or r.rule.group != group):
            continue
        pending += r.txn.amount
        if led.period(kind, r.basis_late).key != period.key:
            at_risk += r.txn.amount
    return pending, at_risk


def card_thresholds(engine: Engine, card_id: str, on: date | None = None) -> list[Threshold]:
    today = on or engine.today
    card = engine.card_by_id[card_id]
    led = engine.ledgers[card_id]
    terms = led.terms
    out: list[Threshold] = []
    seen_groups: set[str] = set()

    for rule in terms.bonuses:
        if rule.requires_selection and rule.requires_selection not in led.selections:
            continue
        if rule.cap and rule.cap.group not in seen_groups:
            seen_groups.add(rule.cap.group)
            period, used, limit = led.cap_status(rule, today)  # type: ignore[misc]
            pending, risk = _pending_in(engine, card_id, rule.group, period, rule.cap.period)
            unit = "bonus cashback" if rule.cap.unit == "reward" else "bonus spend"
            labels = [r.label for r in terms.bonuses if r.cap and r.cap.group == rule.cap.group]
            out.append(
                Threshold(card_id, "cap", f"Cap ({unit}): " + " / ".join(labels), period, used, limit,
                          pending if rule.cap.unit == "spend" else 0.0, risk if rule.cap.unit == "spend" else 0.0)
            )
        for m in led.min_statuses(rule, today) if (rule.min_spend or terms.min_spend) else []:
            key = (m.label, m.period.key)
            if key in seen_groups:
                continue
            seen_groups.add(key)  # type: ignore[arg-type]
            group = None if m.label.startswith("Card") else rule.group
            pending, risk = _pending_in(engine, card_id, group, m.period, m.period.kind)
            out.append(Threshold(card_id, "min", m.label, m.period, m.current, m.required, pending, risk))

    ck = card.custom_period or "statement_month"
    cp = led.period(ck, today)
    spent = led.spend_by_period.get((ck, cp.key), 0.0)
    pend = led.pending_by_period.get((ck, cp.key), 0.0)
    if card.custom_min_spend:
        out.append(Threshold(card_id, "custom_min", "Your minimum target", cp, spent, card.custom_min_spend, pend))
    if card.custom_max_spend:
        out.append(Threshold(card_id, "custom_max", "Your spending limit", cp, spent, card.custom_max_spend, pend))

    if card.welcome_min_spend and card.welcome_deadline and today <= card.welcome_deadline:
        start = card.approved_date or date.min
        spend = sum(
            r.txn.amount for r in led.results
            if r.status != "excluded" and start <= r.txn.txn_date <= card.welcome_deadline
        )
        wp = Period("welcome", "welcome", start if card.approved_date else today, card.welcome_deadline)
        out.append(
            Threshold(card_id, "welcome", f"Welcome offer: {card.welcome_reward or 'sign-up bonus'}",
                      wp, spend, card.welcome_min_spend,
                      note="Check the offer T&Cs: some count posting date and exclude certain MCCs.")
        )
    return out


def all_thresholds(engine: Engine, on: date | None = None) -> list[Threshold]:
    out = []
    for c in engine.active_cards():
        out.extend(card_thresholds(engine, c.id, on))
    return out


def last_window_summary(engine: Engine, card_id: str) -> list[Threshold]:
    """Same thresholds for the previous (closed) window: did we hit them?"""
    led = engine.ledgers[card_id]
    current = card_thresholds(engine, card_id)
    out = []
    for th in current:
        if th.kind not in ("cap", "min"):
            continue
        prev = previous_period(th.period, led.card.statement_day, led.card.approved_date)
        out.extend(t for t in card_thresholds(engine, card_id, prev.end) if t.label == th.label)
    return out
