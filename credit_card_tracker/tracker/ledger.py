"""Per-card rewards ledger.

``CardLedger.run`` replays a card's transactions in the order the bank will
see them (by the date that decides the spend window) and works out, for each
one, which rule applies, how much of it fits under the bonus cap, whether the
minimum spend for that window is met, and how many miles / how much cashback
it earns. The same state answers "what would THIS purchase earn?" for the
purchase advisor.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from .models import Transaction, WalletCard
from .periods import Period, period_for
from .posting import PostingEstimate, PostingEstimator
from .reference import BonusRule, CardTerms, MinSpec

EPS = 1e-9


@dataclass
class Purchase:
    """A (proposed) purchase - same attributes the rules read from a Transaction."""

    amount: float
    merchant: str = ""
    mcc: str = ""
    channel: str = "in_person"
    foreign_currency: bool = False


@dataclass
class MinStatus:
    label: str
    period: Period
    required: float
    current: float  # qualifying spend so far in the window (incl. pending)
    after: float | None = None  # after the proposed purchase

    @property
    def met(self) -> bool:
        return self.current >= self.required - EPS

    @property
    def shortfall(self) -> float:
        return max(self.required - self.current, 0.0)

    @property
    def shortfall_after(self) -> float:
        return max(self.required - (self.after if self.after is not None else self.current), 0.0)


@dataclass
class TxnResult:
    txn: Transaction
    posting: PostingEstimate
    basis: date
    basis_late: date
    status: str  # excluded | base | bonus | bonus_min_unmet
    rule: BonusRule | None
    bonus_spend: float = 0.0
    base_spend: float = 0.0
    reward: float = 0.0
    provisional: bool = False
    window_risk: bool = False
    note: str = ""
    candidates: list[BonusRule] = field(default_factory=list)  # matching rules, top tier first


@dataclass
class PurchaseEval:
    card: WalletCard
    terms: CardTerms
    status: str
    rule: BonusRule | None
    posting: PostingEstimate
    basis: date
    window: Period
    window_late: Period
    rate_applied: float
    bonus_spend: float
    base_spend: float
    reward: float
    potential_reward: float  # if the minimum spend gets met later in the window
    value: float
    potential_value: float
    fx_fee: float
    net_value: float
    cap_limit: float | None
    cap_headroom: float | None
    mins: list[MinStatus] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    good: list[str] = field(default_factory=list)
    info: list[str] = field(default_factory=list)


def reward_value(terms: CardTerms, reward: float, settings: dict[str, Any]) -> float:
    if terms.reward_type == "cashback":
        return reward
    if terms.reward_type == "points":
        return reward * float(settings.get("point_value", 0.005))
    return reward * float(settings.get("mile_value", 0.015))


class CardLedger:
    def __init__(
        self,
        card: WalletCard,
        terms: CardTerms,
        estimator: PostingEstimator,
        today: date,
        settings: dict[str, Any] | None = None,
    ):
        self.card = card
        self.terms = terms
        self.estimator = estimator
        self.today = today
        self.settings = settings or {}
        self.selections = set(card.selected_categories or [])
        self.results: list[TxnResult] = []
        self.cap_used: dict[tuple[str, str], float] = {}
        self.min_totals: dict[tuple[str, str, str], float] = {}
        self.spend_by_period: dict[tuple[str, str], float] = {}  # all spend on the card
        self.pending_by_period: dict[tuple[str, str], float] = {}

        self._card_min_specs: list[MinSpec] = []
        seen = set()
        amounts: dict[str, set[float]] = {}
        for spec in [terms.min_spend] + [r.min_spend for r in terms.bonuses if r.min_spend]:
            if spec and (spec is terms.min_spend or spec.scope == "card"):
                amounts.setdefault(spec.period, set()).add(spec.amount)
                if spec.period not in seen:
                    seen.add(spec.period)
                    self._card_min_specs.append(spec)
        # periods with more than one card-wide minimum = spend tiers (e.g. S$800 / S$1,600)
        self._tiered_periods = {k for k, v in amounts.items() if len(v) > 1}

    # ---- windows -----------------------------------------------------------
    def period(self, kind: str, d: date) -> Period:
        return period_for(kind, d, self.card.statement_day, self.card.approved_date)

    def _basis(self, txn_date: date, posting: PostingEstimate) -> tuple[date, date]:
        if self.terms.window_basis == "transaction_date":
            basis = late = txn_date
            grace = self.terms.window_grace_days
            if grace:
                cutoff = self.period("calendar_month", txn_date).end + timedelta(days=grace)
                if posting.best > cutoff:
                    basis = posting.best
                if posting.late > cutoff:
                    late = posting.late
            return basis, late
        late = posting.actual or posting.late
        return posting.best, late

    def _window_kinds(self) -> list[str]:
        kinds = []
        for r in self.terms.bonuses:
            if r.cap:
                kinds.append(r.cap.period)
            if r.min_spend:
                kinds.append(r.min_spend.period)
        if self.terms.min_spend:
            kinds.append(self.terms.min_spend.period)
        return kinds or ["statement_month"]

    def primary_window_kind(self) -> str:
        return self._window_kinds()[0]

    def _spend_kinds(self) -> list[str]:
        # each window kind once: the custom period is usually statement_month too,
        # and listing it twice would count every purchase twice
        return list(dict.fromkeys(("statement_month", "calendar_month", self.card.custom_period or "statement_month")))

    # ---- minimum spend ---------------------------------------------------
    def _min_keys(self, status: str, rules: list[BonusRule], basis: date) -> list[tuple[str, str, str]]:
        if status == "excluded":
            return []
        keys = [("card", s.period, self.period(s.period, basis).key) for s in self._card_min_specs]
        for rule in rules:
            if rule.min_spend and rule.min_spend.scope in ("rule", "group"):
                spec = rule.min_spend
                key = (rule.group, spec.period, self.period(spec.period, basis).key)
                if key not in keys:
                    keys.append(key)
        return keys

    def _specs_for(self, rule: BonusRule) -> list[tuple[str, MinSpec]]:
        specs: list[tuple[str, MinSpec]] = []
        if self.terms.min_spend:
            specs.append(("card", self.terms.min_spend))
        if rule.min_spend:
            scope = "card" if rule.min_spend.scope == "card" else rule.group
            specs.append((scope, rule.min_spend))
        return specs

    def min_statuses(self, rule: BonusRule, basis: date, extra: float = 0.0) -> list[MinStatus]:
        out = []
        for scope, spec in self._specs_for(rule):
            p = self.period(spec.period, basis)
            cur = self.min_totals.get((scope, spec.period, p.key), 0.0)
            if scope != "card":
                label = f"Minimum for {rule.label}"
            elif spec.period in self._tiered_periods:
                label = f"Card minimum spend (S${spec.amount:,.0f} tier)"
            else:
                label = "Card minimum spend"
            out.append(MinStatus(label, p, spec.amount, cur, cur + extra if extra else None))
        return out

    def _min_met(self, rule: BonusRule, basis: date) -> bool:
        return all(m.met for m in self.min_statuses(rule, basis))

    def _period_open(self, rule: BonusRule, basis: date) -> bool:
        kinds = [s.period for _, s in self._specs_for(rule)] + ([rule.cap.period] if rule.cap else [])
        return any(self.period(k, basis).end >= self.today for k in kinds)

    # ---- the replay --------------------------------------------------------
    def run(self, transactions: list[Transaction]) -> list[TxnResult]:
        mine = [t for t in transactions if t.card_id == self.card.id and not t.deleted]
        results: list[TxnResult] = []
        for t in mine:
            posting = self.estimator.for_transaction(t)
            basis, late = self._basis(t.txn_date, posting)
            status, rule = self.terms.classify(t, self.selections)
            res = TxnResult(t, posting, basis, late, status, rule)
            res.candidates = self.terms.candidates(t, self.selections)
            for k in set(self._window_kinds()):
                if self.period(k, basis).key != self.period(k, late).key:
                    res.window_risk = True
            for key in self._min_keys(status, res.candidates, basis):
                self.min_totals[key] = self.min_totals.get(key, 0.0) + t.amount
            for kind in self._spend_kinds():
                pk = (kind, self.period(kind, basis).key)
                self.spend_by_period[pk] = self.spend_by_period.get(pk, 0.0) + t.amount
                if t.status != "posted":
                    self.pending_by_period[pk] = self.pending_by_period.get(pk, 0.0) + t.amount
            results.append(res)

        results.sort(key=lambda r: (r.basis, r.txn.txn_date, r.txn.created_at))
        for r in results:
            self._apply_reward(r)
        self.results = results
        return results

    def _apply_reward(self, r: TxnResult) -> None:
        t, terms = r.txn, self.terms
        base_rate = terms.base_rate_for(t)
        if r.status == "excluded":
            r.note = "MCC excluded from rewards"
            return
        if r.status == "base" or r.rule is None:
            r.base_spend = t.amount
            r.reward = terms.earn(t.amount, base_rate)
            return
        cands = r.candidates or [r.rule]
        rule = next((c for c in cands if self._min_met(c, r.basis)), None)
        if rule is None:  # no tier qualifies; report the lowest (the nearest to reach)
            r.rule = cands[-1]
            r.status = "bonus_min_unmet"
            r.base_spend = t.amount
            r.reward = terms.earn(t.amount, base_rate)
            r.provisional = self._period_open(r.rule, r.basis)
            r.note = "Minimum spend not met for this window"
            return
        r.rule = rule
        r.provisional = self._period_open(rule, r.basis)
        bonus_spend, reward = self._capped(rule, t.amount, base_rate, r.basis, commit=True)
        r.bonus_spend, r.base_spend, r.reward = bonus_spend, t.amount - bonus_spend, reward
        if bonus_spend + EPS < t.amount:
            r.note = "Bonus cap reached - part earned base rate"

    def _capped(
        self, rule: BonusRule, amount: float, base_rate: float, basis: date, commit: bool
    ) -> tuple[float, float]:
        """(bonus-eligible spend, reward) for ``amount`` under the rule's cap."""
        terms, cap = self.terms, rule.cap
        if cap is None:
            return amount, terms.earn(amount, rule.rate)
        key = (cap.group, self.period(cap.period, basis).key)
        used = self.cap_used.get(key, 0.0)
        if cap.unit == "reward":
            full = terms.earn(amount, rule.rate)
            if amount < 0:
                granted = full
                new_used = max(used + full, 0.0)
                bonus_spend = amount
            else:
                granted = max(min(full, cap.amount - used), 0.0)
                new_used = used + granted
                bonus_spend = amount * (granted / full) if full > 0 else 0.0
            reward = granted + terms.earn(amount - bonus_spend, base_rate)
        else:
            if amount < 0:  # refund: give back cap room, claw back at bonus rate
                bonus_spend = amount
                new_used = max(used + amount, 0.0)
            else:
                bonus_spend = max(min(amount, cap.amount - used), 0.0)
                new_used = used + amount
            reward = terms.earn(bonus_spend, rule.rate) + terms.earn(amount - bonus_spend, base_rate)
        if commit:
            self.cap_used[key] = new_used
        return bonus_spend, reward

    # ---- state queries -----------------------------------------------------
    def cap_status(self, rule: BonusRule, d: date) -> tuple[Period, float, float] | None:
        if not rule.cap:
            return None
        p = self.period(rule.cap.period, d)
        return p, self.cap_used.get((rule.cap.group, p.key), 0.0), rule.cap.amount

    def usage(self, period: Period) -> tuple[int, float]:
        """(purchases, net spend) in ``period`` that are not excluded from rewards."""
        rs = [r for r in self.results if r.status != "excluded" and period.contains(r.basis)]
        return sum(1 for r in rs if r.txn.amount > 0), sum(r.txn.amount for r in rs)

    def total_reward(self, start: date | None = None, end: date | None = None) -> float:
        return sum(
            r.reward
            for r in self.results
            if (start is None or r.basis >= start) and (end is None or r.basis <= end)
        )

    # ---- what-if -----------------------------------------------------------
    def evaluate(self, p: Purchase, txn_date: date) -> PurchaseEval:
        terms, card = self.terms, self.card
        posting = self.estimator.estimate(card.id, txn_date, p.channel, p.foreign_currency)
        basis, late = self._basis(txn_date, posting)
        status, rule = terms.classify(p, self.selections)
        kind = rule.cap.period if rule and rule.cap else self.primary_window_kind()
        window, window_late = self.period(kind, basis), self.period(kind, late)
        base_rate = terms.base_rate_for(p)
        warnings: list[str] = []
        good: list[str] = []
        info: list[str] = []
        mins: list[MinStatus] = []
        cap_limit = cap_headroom = None
        rate_applied = base_rate
        bonus_spend = 0.0

        if status == "excluded":
            reward = potential = 0.0
            warnings.append(f"MCC {p.mcc} is excluded from rewards on this card.")
        elif status == "base" or rule is None:
            reward = potential = terms.earn(p.amount, base_rate)
        else:
            cands = terms.candidates(p, self.selections)
            chosen = None
            for cand in cands:
                ms = self.min_statuses(cand, basis, extra=p.amount)
                if all((m.current if m.after is None else m.after) >= m.required - EPS for m in ms):
                    chosen, mins = cand, ms
                    break
            rule = chosen or cands[-1]
            if chosen is None:
                mins = self.min_statuses(rule, basis, extra=p.amount)
            if rule.cap:
                _, used, limit = self.cap_status(rule, basis)  # type: ignore[misc]
                cap_limit = limit
                cap_headroom = max(limit - used, 0.0)
            bonus_spend, bonus_reward = self._capped(rule, p.amount, base_rate, basis, commit=False)
            if chosen is not None:
                status = "bonus"
                reward = potential = bonus_reward
                rate_applied = rule.rate
                good.append(f"Earns {terms.rate_label(rule.rate)}: {rule.label}.")
                top = cands[0]
                if top is not rule:  # a lower spend tier applies; say what the next one needs
                    potential = self._capped(top, p.amount, base_rate, basis, commit=False)[1]
                    short = next((m for m in self.min_statuses(top, basis, extra=p.amount)
                                  if m.shortfall_after > EPS), None)
                    if short and top.rate > rule.rate + EPS:
                        info.append(f"S${short.shortfall_after:,.2f} more card spend by {short.period.end:%d %b} "
                                    f"lifts this to {terms.rate_label(top.rate)} ({top.label}).")
            else:
                status = "bonus_min_unmet"
                reward = terms.earn(p.amount, base_rate)
                potential = bonus_reward
                for m in mins:
                    if m.shortfall_after > EPS:
                        warnings.append(
                            f"{m.label}: S${m.shortfall_after:,.2f} more needed by "
                            f"{m.period.end:%d %b} for the bonus to apply."
                        )
            for m in mins:
                if not m.met and m.shortfall_after <= EPS:
                    good.append(f"This purchase completes the {m.label.lower()} ({m.period.label}).")
            if cap_headroom is not None:
                if cap_headroom <= EPS:
                    warnings.append(f"Bonus cap (S${cap_limit:,.0f}) already used up for {window.label}.")
                elif cap_headroom + EPS < p.amount:
                    warnings.append(
                        f"Only S${cap_headroom:,.2f} of bonus cap left for {window.label}; "
                        "the rest earns the base rate."
                    )

        current = self.period(kind, txn_date)
        if window.key != current.key:
            info.append(
                f"Expected to post {posting.typical:%a %d %b}, so it counts towards the next window "
                f"({window.label}), not the current one ({current.label})."
            )
        if window.key != window_late.key:
            if self.terms.window_basis == "posting_date":
                safe = self._last_safe_day(window, p)
                advice = (
                    f"Buy by {safe:%a %d %b} to be sure it counts in this window."
                    if safe else
                    f"No purchase date left in this window is safe; if the bonus matters, wait until "
                    f"{window_late.start:%d %b} (new window)."
                )
                warnings.append(
                    f"May post as late as {posting.late:%a %d %b} and fall into the next window "
                    f"({window_late.label}). {advice}"
                )
            else:
                warnings.append(f"Late posting could move this into {window_late.label}.")

        cmin, cmax = card.custom_min_spend, card.custom_max_spend
        if cmin or cmax:
            ck = card.custom_period or "statement_month"
            cp = self.period(ck, basis)
            spent = self.spend_by_period.get((ck, cp.key), 0.0)
            if cmax and spent + p.amount > cmax + EPS:
                warnings.append(f"Goes over your own S${cmax:,.0f} limit for this card ({cp.label}).")
            if cmin and spent < cmin <= spent + p.amount:
                good.append(f"Reaches your S${cmin:,.0f} target for this card ({cp.label}).")

        if card.credit_limit:
            sp = self.period("statement_month", basis)
            bal = self.spend_by_period.get(("statement_month", sp.key), 0.0)
            if bal + p.amount > 0.9 * card.credit_limit:
                warnings.append("Would use over 90% of the credit limit this cycle.")

        fx_fee = round(p.amount * terms.fcy_fee_pct / 100, 2) if p.foreign_currency else 0.0
        if fx_fee:
            warnings.append(f"Foreign-currency fee about S${fx_fee:,.2f} ({terms.fcy_fee_pct}%).")
        value = reward_value(terms, reward, self.settings)
        potential_value = reward_value(terms, potential, self.settings)
        return PurchaseEval(
            card=card,
            terms=terms,
            status=status,
            rule=rule,
            posting=posting,
            basis=basis,
            window=window,
            window_late=window_late,
            rate_applied=rate_applied,
            bonus_spend=bonus_spend if status == "bonus" else 0.0,
            base_spend=p.amount - (bonus_spend if status == "bonus" else 0.0),
            reward=reward,
            potential_reward=potential,
            value=value,
            potential_value=potential_value,
            fx_fee=fx_fee,
            net_value=value - fx_fee,
            cap_limit=cap_limit,
            cap_headroom=cap_headroom,
            mins=mins,
            warnings=warnings,
            good=good,
            info=info,
        )

    def commit(self, p: Purchase, txn_date: date) -> PurchaseEval:
        """Evaluate a purchase and add it to this ledger's running state.

        Used for what-if reviews ("what if this card did not exist?"). It is a
        forward-only approximation: a minimum spend reached later in a window
        does not retroactively upgrade purchases committed earlier.
        """
        ev = self.evaluate(p, txn_date)
        basis = ev.basis
        status, _ = self.terms.classify(p, self.selections)
        for key in self._min_keys(status, self.terms.candidates(p, self.selections), basis):
            self.min_totals[key] = self.min_totals.get(key, 0.0) + p.amount
        for kind in self._spend_kinds():
            pk = (kind, self.period(kind, basis).key)
            self.spend_by_period[pk] = self.spend_by_period.get(pk, 0.0) + p.amount
        if ev.status == "bonus" and ev.rule is not None:
            self._capped(ev.rule, p.amount, self.terms.base_rate_for(p), basis, commit=True)
        return ev

    def _last_safe_day(self, window: Period, p: Purchase) -> date | None:
        """Latest purchase date (today or later) whose late-case posting stays inside ``window``."""
        d = window.end
        while d >= max(self.today, window.start):
            if self.estimator.estimate(self.card.id, d, p.channel, p.foreign_currency).late <= window.end:
                return d
            d -= timedelta(days=1)
        return None
