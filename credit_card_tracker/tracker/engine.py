"""One object that ties data + reference terms + calculations together."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from .ledger import CardLedger, Purchase, PurchaseEval
from .models import Transaction, WalletCard
from .posting import PostingEstimator
from .reference import CardTerms, category_for_mcc, load_catalog


@dataclass
class Engine:
    wallet: list[WalletCard]
    transactions: list[Transaction]
    settings: dict[str, Any]
    catalog: dict[str, CardTerms]
    today: date

    @classmethod
    def from_repo(cls, repo, today: date | None = None) -> "Engine":
        return cls(
            wallet=repo.wallet(),
            transactions=repo.transactions(),
            settings=repo.settings(),
            catalog=load_catalog(repo.card_overrides()),
            today=today or date.today(),
        )

    def __post_init__(self) -> None:
        self.card_by_id = {c.id: c for c in self.wallet}
        bank_of_card = {c.id: self.terms_for(c).bank for c in self.wallet}
        self.estimator = PostingEstimator(
            self.wallet, self.transactions, bank_of_card, self.settings.get("country", "SG")
        )
        self.ledgers: dict[str, CardLedger] = {}
        for card in self.wallet:
            led = CardLedger(card, self.terms_for(card), self.estimator, self.today, self.settings)
            led.run(self.transactions)
            self.ledgers[card.id] = led
        self.result_by_txn = {r.txn.id: r for led in self.ledgers.values() for r in led.results}

    def terms_for(self, card: WalletCard) -> CardTerms:
        return self.catalog.get(card.catalog_id) or self.catalog["generic"]

    def active_cards(self) -> list[WalletCard]:
        return [c for c in self.wallet if c.active]

    def card_label(self, card_id: str) -> str:
        c = self.card_by_id.get(card_id)
        if not c:
            return "Cash / other"
        tail = f" ...{c.last4}" if c.last4 else ""
        holder = f" ({c.holder})" if c.holder else ""
        return f"{c.nickname}{tail}{holder}"

    def category(self, t: Transaction) -> str:
        return t.category or category_for_mcc(t.mcc)

    def advise(self, purchase: Purchase, txn_date: date, holder: str | None = None) -> list[PurchaseEval]:
        cards = [c for c in self.active_cards() if holder in (None, "", "Anyone") or c.holder in ("", holder)]
        evals = [self.ledgers[c.id].evaluate(purchase, txn_date) for c in cards]

        def rank(e: PurchaseEval):
            unlock = 1 if any(not m.met and m.shortfall_after <= 1e-9 for m in e.mins) else 0
            return (e.status != "excluded", round(e.net_value, 4), unlock, e.potential_value)

        return sorted(evals, key=rank, reverse=True)
