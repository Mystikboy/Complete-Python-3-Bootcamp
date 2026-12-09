"""Min / max spend status for every card in its current spend windows."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from .engine import Engine
from .fees import monthly_fee_free, monthly_fee_waived
from .periods import Period, previous_period


@dataclass
class Threshold:
    card_id: str
    kind: str  # cap | min | custom_min | custom_max | welcome | fee_waiver
    label: str
    period: Period
    used: float
    limit: float
    pending: float = 0.0  # part of ``used`` that hasn't posted yet
    at_risk: float = 0.0  # pending spend that could still slip into the next window
    note: str = ""
    met: bool | None = None  # set when "met" isn't simply used >= limit (fee waivers)

    @property
    def remaining(self) -> float:
        return self.limit - self.used

    @property
    def pct(self) -> float:
        return 0.0 if self.limit <= 0 else self.used / self.limit

    @property
    def status(self) -> str:
        if self.met is not None:
            return "met" if self.met else "unmet"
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
            labels = [r.label for r in terms.bonuses if r.cap and r.cap.group == rule.cap.group]
            eff = rule
            tiers = [r for r in terms.bonuses if r.cap and r.cap.group == rule.cap.group
                     and not (r.requires_selection and r.requires_selection not in led.selections)]
            if len({r.min_spend.amount if r.min_spend else 0.0 for r in tiers}) > 1:
                # spend tiers share one cap group: show the tier in effect (or the first to reach)
                eff = next((r for r in tiers if led._min_met(r, today)), tiers[-1])
                labels = [eff.label]
            period, used, limit = led.cap_status(eff, today)  # type: ignore[misc]
            pending, risk = _pending_in(engine, card_id, eff.group, period, eff.cap.period)  # type: ignore[union-attr]
            spend_cap = eff.cap.unit == "spend"  # type: ignore[union-attr]
            unit = "bonus spend" if spend_cap else "bonus cashback"
            out.append(
                Threshold(card_id, "cap", f"Cap ({unit}): " + " / ".join(labels), period, used, limit,
                          pending if spend_cap else 0.0, risk if spend_cap else 0.0)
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

    mf = terms.monthly_fee
    if mf and (mf.waive_txns or mf.waive_spend):
        mp = led.period("calendar_month", today)
        if not monthly_fee_free(card, mf, mp.start):
            count, spend = led.usage(mp)
            conds = ([f"{mf.waive_txns} transactions"] if mf.waive_txns else []) + \
                ([f"S${mf.waive_spend:,.0f} spend"] if mf.waive_spend else [])
            note = f"{count} of {mf.waive_txns} transactions" if mf.waive_txns else f"{count} transactions"
            if mf.waive_spend:
                note += f" and S${spend:,.0f} of S${mf.waive_spend:,.0f} spend"
            note += f" so far; either one waives the S${mf.amount:,.2f} fee for {mp.label}."
            used, limit = (spend, mf.waive_spend) if mf.waive_spend else (float(count), float(mf.waive_txns))
            out.append(Threshold(card_id, "fee_waiver", "Monthly fee waiver: " + " or ".join(conds), mp, used, limit,
                                 note=note, met=monthly_fee_waived(mf, count, spend)))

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
