"""Everything that deserves your attention, in one list (dashboard + daily digest)."""

from __future__ import annotations

from dataclasses import dataclass

from .budget import month_budget
from .engine import Engine
from .fees import annual_fee_status, payment_dues
from .models import FeeEvent
from .review import review_cards
from .thresholds import all_thresholds
from .tnc_monitor import staleness

LEVELS = {"urgent": 0, "warning": 1, "info": 2}


@dataclass
class Alert:
    level: str  # urgent | warning | info
    title: str
    detail: str
    card_id: str = ""
    kind: str = ""


def collect_alerts(engine: Engine, fee_events: list[FeeEvent]) -> list[Alert]:
    out: list[Alert] = []
    today = engine.today
    verdicts: dict[str, str] | None = None
    for card in engine.active_cards():
        st = annual_fee_status(engine, fee_events, card)
        label = engine.card_label(card.id)
        if st.status in ("upcoming", "billed"):
            if verdicts is None:  # the review is only needed when a fee is near
                verdicts = {rv.card.id: f" Card review says {rv.recommendation}: {rv.reasons[0]}"
                            if rv.reasons else f" Card review says {rv.recommendation}."
                            for rv in review_cards(engine, fee_events)}
            detail = f"{st.message} {st.tip}{verdicts.get(card.id, '')}"
            if st.status == "upcoming":
                out.append(Alert("warning", f"Annual fee soon: {label}", detail, card.id, "af"))
            else:
                out.append(Alert("urgent", f"Annual fee billed: {label}", detail, card.id, "af"))
        elif st.status == "none":
            out.append(Alert("info", f"No annual-fee date: {label}", st.message, card.id, "af"))

    for due in payment_dues(engine):
        if due.status == "soon":
            out.append(Alert(
                "urgent" if due.days_until <= 2 else "warning",
                f"Payment due {due.due_date:%a %d %b}: {engine.card_label(due.card.id)}",
                f"Statement of {due.statement_date:%d %b} (about S${due.statement_spend:,.2f} tracked). "
                "Pay in full to avoid interest.", due.card.id, "payment"))

    for th in all_thresholds(engine):
        label = engine.card_label(th.card_id)
        days = th.days_left(today)
        if th.kind in ("min", "custom_min", "welcome") and th.status == "unmet" and th.used > 0:
            level = "urgent" if days <= 5 else ("warning" if days <= 14 else "info")
            out.append(Alert(level, f"S${th.remaining:,.0f} to go: {th.label} - {label}",
                             f"S${th.used:,.0f} of S${th.limit:,.0f} in {th.period.label}; {days} day(s) left.",
                             th.card_id, "min"))
        elif th.kind == "cap" and th.status in ("warn", "full"):
            msg = "Cap reached - switch cards for this category." if th.status == "full" else \
                f"Only S${th.remaining:,.0f} of bonus cap left ({th.period.label})."
            out.append(Alert("warning" if th.status == "full" else "info", f"{th.label.split(':')[0]}: {label}",
                             msg, th.card_id, "cap"))
        elif th.kind == "fee_waiver" and th.status == "unmet" and days <= 10:
            out.append(Alert("urgent" if days <= 3 else "warning", f"Avoid the monthly fee: {label}",
                             f"{th.note} {days} day(s) left.", th.card_id, "fee"))
        elif th.kind == "custom_max" and th.status in ("warn", "over"):
            out.append(Alert("warning", f"Your limit on {label}",
                             f"S${th.used:,.0f} of S${th.limit:,.0f} ({th.period.label}).", th.card_id, "custom"))
        if th.at_risk > 0:
            out.append(Alert("info", f"Pending spend may slip into next window: {label}",
                             f"S${th.at_risk:,.2f} not yet posted could land after {th.period.end:%d %b} "
                             f"({th.label}).", th.card_id, "posting"))

    mb = month_budget(engine)
    if mb.total.budget > 0:
        if mb.total.status == "over":
            out.append(Alert("urgent", "Monthly budget exceeded",
                             f"S${mb.total.spent:,.0f} spent vs S${mb.total.budget:,.0f}.", kind="budget"))
        elif mb.total.status in ("trending_over", "warn"):
            out.append(Alert("warning", "Budget trending over",
                             f"S${mb.total.spent:,.0f} spent; on pace for S${mb.total.projected:,.0f} "
                             f"vs S${mb.total.budget:,.0f}.", kind="budget"))
    for line in mb.categories:
        if line.status == "over":
            out.append(Alert("warning", f"{line.name} over budget",
                             f"S${line.spent:,.0f} of S${line.budget:,.0f}.", kind="budget"))

    stale_days = int(engine.settings.get("stale_terms_days", 90))
    for cat_id in sorted({c.catalog_id for c in engine.active_cards()}):
        terms = engine.catalog.get(cat_id)
        if not terms:
            continue
        age, stale = staleness(terms, today, stale_days)
        if stale:
            out.append(Alert("info", f"Card terms may be out of date: {terms.name}",
                             f"Last verified {age} days ago. Check the Card terms page.", kind="terms"))
    if today.month in (1, 4, 7, 10) and today.day <= 7 and engine.active_cards():
        out.append(Alert("info", "Quarterly card review",
                         "A new quarter: open Card review to see which cards are still worth keeping "
                         "and whether a different card would earn more on your spending.", kind="review"))
    return sorted(out, key=lambda a: LEVELS[a.level])
