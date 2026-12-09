"""Annual-fee and payment-due tracking."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from .engine import Engine
from .ledger import CardLedger
from .models import FeeEvent, WalletCard
from .periods import add_years, period_for, previous_period
from .reference import MonthlyFee, bank_profile


@dataclass
class AnnualFeeStatus:
    card: WalletCard
    fee_date: date | None
    amount: float | None
    days_until: int | None
    status: str  # none | no_fee | later | upcoming | billed | resolved
    message: str
    tip: str
    history: list[FeeEvent]

    @property
    def waiver_rate(self) -> float | None:
        decided = [e for e in self.history if e.outcome in ("waived", "paid", "paid_for_bonus")]
        if not decided:
            return None
        return sum(e.outcome == "waived" for e in decided) / len(decided)


def annual_fee_status(engine: Engine, events: list[FeeEvent], card: WalletCard) -> AnnualFeeStatus:
    terms = engine.terms_for(card)
    amount = card.annual_fee_amount if card.annual_fee_amount is not None else terms.annual_fee
    tip = bank_profile(terms.bank).get("fee_waiver_tip", "Call the card hotline or use in-app chat.")
    history = sorted((e for e in events if e.card_id == card.id), key=lambda e: e.fee_date, reverse=True)
    lead = int(engine.settings.get("af_alert_days", 30))
    d = card.annual_fee_date
    if terms.card_type == "debit" or amount == 0:
        msg = "Debit card: no annual fee and no bill to pay." if terms.card_type == "debit" else "No annual fee."
        if terms.monthly_fee:
            msg += f" {monthly_fee_text(terms.monthly_fee)}."
        return AnnualFeeStatus(card, d, amount, None if d is None else (d - engine.today).days, "no_fee",
                               msg, tip, history)
    if d is None:
        return AnnualFeeStatus(card, None, amount, None, "none",
                               "Add the next annual-fee date (card anniversary) to get reminders.", tip, history)
    resolved = next((e for e in history if e.fee_date == d and e.outcome != "pending"), None)
    days = (d - engine.today).days
    if resolved:
        status, msg = "resolved", f"{resolved.outcome.replace('_', ' ').title()} on {resolved.resolved_on or resolved.fee_date:%d %b %Y}."
    elif days > lead:
        status, msg = "later", f"Annual fee expected {d:%d %b %Y} ({days} days)."
    elif days > 0:
        status, msg = "upcoming", f"Annual fee bills in {days} days ({d:%d %b %Y}). Plan your waiver request."
    elif days >= -45:
        status, msg = "billed", (
            f"Annual fee should have billed on {d:%d %b %Y}. Request the waiver now - "
            "banks usually only reverse it within ~30-60 days of billing."
        )
    else:
        status, msg = "billed", f"Annual fee date {d:%d %b %Y} passed {-days} days ago - log the outcome."
    return AnnualFeeStatus(card, d, amount, days, status, msg, tip, history)


def monthly_fee_text(mf: MonthlyFee) -> str:
    conds = ([f"{mf.waive_txns} transactions"] if mf.waive_txns else []) + \
        ([f"S${mf.waive_spend:,.0f} spend"] if mf.waive_spend else [])
    text = f"Monthly fee S${mf.amount:,.2f}"
    if conds:
        text += ", waived in any calendar month with " + " or ".join(conds)
    if mf.free_months:
        text += f" (free for the first {mf.free_months} months)"
    return text


def months_between(a: date, b: date) -> int:
    return (b.year - a.year) * 12 + b.month - a.month


def monthly_fee_free(card: WalletCard, mf: MonthlyFee, month_start: date) -> bool:
    """True if the card is still in its fee-free months after approval."""
    return bool(card.approved_date and mf.free_months) and months_between(card.approved_date, month_start) < mf.free_months


def monthly_fee_waived(mf: MonthlyFee, count: int, spend: float) -> bool:
    if not (mf.waive_txns or mf.waive_spend):
        return False
    return bool(mf.waive_txns and count >= mf.waive_txns) or bool(mf.waive_spend and spend >= mf.waive_spend - 1e-9)


def monthly_fee_history(led: CardLedger, mf: MonthlyFee, start: date, today: date) -> tuple[int, int]:
    """(full months checked, months the monthly fee would have been charged) since ``start``.

    Only whole calendar months after the first tracked purchase count, so a
    month you started tracking halfway through is not held against the card.
    """
    if not led.results:
        return 0, 0
    bound = max(start, min(r.basis for r in led.results))
    card = led.card
    p = previous_period(led.period("calendar_month", today), card.statement_day, card.approved_date)
    checked = charged = 0
    while p.start >= bound:
        if not monthly_fee_free(card, mf, p.start):
            checked += 1
            if not monthly_fee_waived(mf, *led.usage(p)):
                charged += 1
        p = previous_period(p, card.statement_day, card.approved_date)
    return checked, charged


def record_fee_outcome(card: WalletCard, outcome: str, resolved_on: date, notes: str = "",
                       channel: str = "", amount: float | None = None) -> FeeEvent:
    """Create the event and roll the card's next annual-fee date forward one year."""
    assert card.annual_fee_date is not None
    event = FeeEvent(card_id=card.id, fee_date=card.annual_fee_date, outcome=outcome,
                     amount=amount, resolved_on=resolved_on, notes=notes, channel=channel)
    if outcome != "cancelled":
        card.annual_fee_date = add_years(card.annual_fee_date, 1)
    else:
        card.active = False
    return event


@dataclass
class PaymentDue:
    card: WalletCard
    statement_date: date
    due_date: date
    days_until: int
    statement_spend: float
    status: str  # ok | soon | overdue_check


def payment_dues(engine: Engine) -> list[PaymentDue]:
    out = []
    alert = int(engine.settings.get("payment_alert_days", 5))
    for card in engine.active_cards():
        terms = engine.terms_for(card)
        if terms.card_type == "debit":  # paid straight from the bank account
            continue
        days = card.payment_due_days or int(bank_profile(terms.bank).get("payment_due_days", 25))
        current = period_for("statement_month", engine.today, card.statement_day)
        last_close = current.start - timedelta(days=1)
        due = last_close + timedelta(days=days)
        stmt = last_close
        if due < engine.today:  # last statement already settled; show the next one
            stmt = current.end
            due = current.end + timedelta(days=days)
        led = engine.ledgers[card.id]
        sp = led.period("statement_month", stmt)
        spend = led.spend_by_period.get(("statement_month", sp.key), 0.0)
        until = (due - engine.today).days
        status = "soon" if until <= alert else "ok"
        out.append(PaymentDue(card, stmt, due, until, spend, status))
    return sorted(out, key=lambda p: p.due_date)
