"""Periodic card review: which cards earn their keep, which to drop, what to add.

The key number is *incremental value*: how much reward value the household
would lose if the card disappeared and its purchases went to the best other
card in the wallet instead. A card can earn lots of miles and still add little
if another card would have earned nearly the same on that spend.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from .engine import Engine
from .fees import monthly_fee_history
from .ledger import CardLedger, Purchase, reward_value
from .models import FeeEvent, Transaction, WalletCard
from .periods import previous_period
from .reference import CardTerms


@dataclass
class CardReview:
    card: WalletCard
    terms: CardTerms
    months_held: int | None
    txn_count: int
    spend: float
    reward: float
    value: float
    annual_fee: float
    incremental_value: float
    waiver_rate: float | None
    cap_full_windows: int = 0
    overflow_spend: float = 0.0
    min_missed_windows: int = 0
    fee_months_checked: int = 0
    fee_months_charged: int = 0
    recommendation: str = "REVIEW"
    reasons: list[str] = field(default_factory=list)

    @property
    def net_value(self) -> float:
        return self.incremental_value - self.annual_fee


@dataclass
class AddSuggestion:
    terms: CardTerms
    extra_value: float
    annual_fee: float
    moved_spend: float

    @property
    def net(self) -> float:
        return self.extra_value - self.annual_fee


def _purchase(t: Transaction) -> Purchase:
    return Purchase(t.amount, t.merchant, t.mcc, t.channel, t.foreign_currency)


def _window_txns(engine: Engine, start: date) -> list[Transaction]:
    return [t for t in engine.transactions if t.txn_date >= start and t.amount > 0]


def _fresh_ledgers(engine: Engine, cards: list[WalletCard], keep: list[Transaction]) -> dict[str, CardLedger]:
    out = {}
    for c in cards:
        led = CardLedger(c, engine.terms_for(c), engine.estimator, engine.today, engine.settings)
        led.run(keep)
        out[c.id] = led
    return out


def _reassign_value(engine: Engine, ledgers: dict[str, CardLedger], moved: list[Transaction]) -> float:
    """Greedily put each moved purchase on the best card; return the value earned."""
    total = 0.0
    for t in sorted(moved, key=lambda x: x.txn_date):
        if not ledgers:
            break
        p = _purchase(t)
        best_id, best_val = None, None
        for cid, led in ledgers.items():
            v = led.evaluate(p, t.txn_date).value
            if best_val is None or v > best_val:
                best_id, best_val = cid, v
        total += ledgers[best_id].commit(p, t.txn_date).value  # type: ignore[index]
    return total


def review_cards(engine: Engine, fee_events: list[FeeEvent], months: int = 12) -> list[CardReview]:
    start = engine.today - timedelta(days=round(months * 30.44))
    in_window = _window_txns(engine, start)
    reviews = []
    for card in engine.wallet:
        if not card.active:
            continue
        terms = engine.terms_for(card)
        led = engine.ledgers[card.id]
        mine = [r for r in led.results if r.txn.txn_date >= start and r.txn.amount > 0]
        value = sum(reward_value(terms, r.reward, engine.settings) for r in mine)
        others = [c for c in engine.active_cards() if c.id != card.id]
        moved = [t for t in in_window if t.card_id == card.id]
        keep = [t for t in engine.transactions if t.card_id != card.id]
        alt_value = _reassign_value(engine, _fresh_ledgers(engine, others, keep), moved) if moved else 0.0
        fee = card.annual_fee_amount if card.annual_fee_amount is not None else (terms.annual_fee or 0.0)
        checked = charged = 0
        if terms.monthly_fee:
            checked, charged = monthly_fee_history(led, terms.monthly_fee, start, engine.today)
            fee += charged * terms.monthly_fee.amount
        decided = [e for e in fee_events if e.card_id == card.id and e.outcome in ("waived", "paid", "paid_for_bonus")]
        waiver_rate = (sum(e.outcome == "waived" for e in decided) / len(decided)) if decided else None
        held = None
        if card.approved_date:
            held = (engine.today.year - card.approved_date.year) * 12 + engine.today.month - card.approved_date.month

        rv = CardReview(
            card=card, terms=terms, months_held=held, txn_count=len(mine),
            spend=sum(r.txn.amount for r in mine), reward=sum(r.reward for r in mine), value=value,
            annual_fee=float(fee), incremental_value=value - alt_value, waiver_rate=waiver_rate,
            fee_months_checked=checked, fee_months_charged=charged,
        )
        _cap_and_min_history(engine, led, rv, start)
        _recommend(rv, engine)
        reviews.append(rv)
    return sorted(reviews, key=lambda r: r.net_value, reverse=True)


def _cap_and_min_history(engine: Engine, led: CardLedger, rv: CardReview, start: date) -> None:
    for rule in led.terms.bonuses:
        if rule.requires_selection and rule.requires_selection not in led.selections:
            continue
        if rule.cap and rule.cap.unit == "spend":
            p = led.period(rule.cap.period, engine.today)
            p = previous_period(p, led.card.statement_day, led.card.approved_date)
            while p.end >= start:
                used = led.cap_used.get((rule.cap.group, p.key), 0.0)
                if used >= rule.cap.amount - 1e-9:
                    rv.cap_full_windows += 1
                    rv.overflow_spend += used - rule.cap.amount
                p = previous_period(p, led.card.statement_day, led.card.approved_date)
    rv.min_missed_windows = len({
        (r.rule.group if r.rule else "", led.period(led.primary_window_kind(), r.basis).key)
        for r in led.results
        if r.status == "bonus_min_unmet" and not r.provisional and r.txn.txn_date >= start
    })


def _recommend(rv: CardReview, engine: Engine) -> None:
    reasons = rv.reasons
    fee = rv.annual_fee
    likely_waived = rv.waiver_rate is not None and rv.waiver_rate >= 0.5
    if rv.months_held is not None and rv.months_held < 4:
        rv.recommendation = "NEW"
        reasons.append("Held under 4 months - review again after a few statement cycles.")
    elif rv.txn_count == 0:
        rv.recommendation = "DROP" if fee > 0 else "KEEP (BACKUP)"
        reasons.append("No spend on this card in the review period.")
        if fee > 0:
            reasons.append("Cancel before the annual fee bills (after moving any points out), "
                           "unless you want it for credit history.")
    elif rv.net_value >= 0:
        rv.recommendation = "KEEP"
        reasons.append(
            f"Adds about S${rv.incremental_value:,.0f} a year over your next-best cards"
            + (f", more than its S${fee:,.0f} fee." if fee else ".")
        )
    elif rv.incremental_value > 0:
        rv.recommendation = "KEEP IF WAIVED"
        reasons.append(
            f"Adds S${rv.incremental_value:,.0f} a year but the fee is S${fee:,.0f}: "
            "worth keeping only if the annual fee is waived."
        )
        if likely_waived:
            reasons.append(f"Your waiver success rate on this card is {rv.waiver_rate:.0%}.")
    else:
        rv.recommendation = "DROP"
        reasons.append("Your other cards would earn as much on this spend.")
    if rv.cap_full_windows:
        reasons.append(
            f"Bonus cap was maxed in {rv.cap_full_windows} window(s) with about "
            f"S${rv.overflow_spend:,.0f} of spend beyond it - a second card for that category would help."
        )
    if rv.min_missed_windows:
        reasons.append(f"Minimum spend missed in {rv.min_missed_windows} window(s); "
                       "consolidate spend on this card or move it elsewhere.")
    mf = rv.terms.monthly_fee
    if mf and rv.fee_months_checked:
        if rv.fee_months_charged:
            reasons.append(
                f"The S${mf.amount:,.2f} monthly fee would have applied in {rv.fee_months_charged} of "
                f"{rv.fee_months_checked} tracked month(s) (S${rv.fee_months_charged * mf.amount:,.2f}, "
                "counted in the fee above).")
        else:
            reasons.append(f"Monthly fee waived in all {rv.fee_months_checked} tracked month(s).")
    if rv.terms.confidence == "low":
        reasons.append("Card terms in the catalog are low-confidence: verify on the Card terms page.")


def suggest_additions(engine: Engine, months: int = 12, limit: int = 3) -> list[AddSuggestion]:
    """Catalog cards you don't hold that would add the most value on your spend."""
    start = engine.today - timedelta(days=round(months * 30.44))
    held = {c.catalog_id for c in engine.wallet if c.active}
    txns = _window_txns(engine, start)
    if not txns:
        return []
    current_value = {}
    for t in txns:
        r = engine.result_by_txn.get(t.id)
        current_value[t.id] = (
            reward_value(engine.ledgers[t.card_id].terms, r.reward, engine.settings) if r else 0.0
        )
    out = []
    for cid, terms in engine.catalog.items():
        if cid in held or cid == "generic":
            continue
        fake = WalletCard(catalog_id=cid, nickname=terms.name, id=f"what-if-{cid}", statement_day=1)
        if terms.selectable_categories:
            fake.selected_categories = _best_selection(engine, terms, txns)
        led = CardLedger(fake, terms, engine.estimator, engine.today, engine.settings)
        led.run([])
        gain = moved = 0.0
        for t in sorted(txns, key=lambda x: x.txn_date):
            p = _purchase(t)
            ev = led.evaluate(p, t.txn_date)
            if ev.value > current_value[t.id] + 0.01:
                led.commit(p, t.txn_date)
                gain += ev.value - current_value[t.id]
                moved += t.amount
        annual = gain * 12 / months
        out.append(AddSuggestion(terms, annual, float(terms.annual_fee or 0.0), moved * 12 / months))
    out.sort(key=lambda s: s.net, reverse=True)
    return [s for s in out if s.net > 0][:limit]


def _best_selection(engine: Engine, terms: CardTerms, txns: list[Transaction]) -> list[str]:
    scores = {}
    for cat in terms.selectable_categories:
        spend = 0.0
        for t in txns:
            status, rule = terms.classify(t, [cat])
            if status == "bonus" and rule and rule.requires_selection == cat:
                spend += t.amount
        scores[cat] = spend
    ranked = sorted(scores, key=scores.get, reverse=True)  # type: ignore[arg-type]
    return ranked[: max(terms.max_selections, 1)]

