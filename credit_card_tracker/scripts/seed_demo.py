"""Fill a folder with realistic demo data so you can try the app.

    python scripts/seed_demo.py demo_data
    TRACKER_DATA_DIR=demo_data streamlit run app.py
"""

from __future__ import annotations

import random
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker.models import FeeEvent, Transaction, WalletCard  # noqa: E402
from tracker.posting import add_business_days  # noqa: E402
from tracker.repository import Repository  # noqa: E402
from tracker.storage import LocalFolderStorage  # noqa: E402

PURCHASES = [  # merchant, mcc, channel, low, high, foreign
    ("NTUC FairPrice", "5411", "mobile_contactless", 40, 180, False),
    ("GrabFood", "5814", "online", 15, 45, False),
    ("Grab rides", "4121", "online", 12, 30, False),
    ("Shopee", "5262", "online", 20, 120, False),
    ("Uniqlo", "5651", "in_person", 40, 150, False),
    ("Din Tai Fung", "5812", "mobile_contactless", 60, 160, False),
    ("Shell", "5541", "contactless_card", 60, 110, False),
    ("Singtel", "4814", "recurring", 60, 60, False),
    ("Agoda", "4722", "online", 200, 600, True),
    ("Watsons", "5912", "mobile_contactless", 15, 60, False),
]


def main(folder: str, today: date | None = None) -> None:
    today = today or date.today()
    repo = Repository(LocalFolderStorage(folder))
    repo.save_settings({"users": ["Me", "Spouse"], "monthly_budget": 4500.0})
    cards = [
        WalletCard(catalog_id="citi_rewards", nickname="Citi Rewards", holder="Me", last4="1111",
                   statement_day=15, annual_fee_date=today + timedelta(days=21), approved_date=date(2024, 1, 5)),
        WalletCard(catalog_id="dbs_wwmc", nickname="DBS WWMC", holder="Spouse", last4="2222",
                   statement_day=20, annual_fee_date=today + timedelta(days=140), approved_date=date(2023, 5, 1)),
        WalletCard(catalog_id="uob_preferred_visa", nickname="UOB PPV", holder="Me", last4="3333",
                   statement_day=3, annual_fee_date=today - timedelta(days=10), approved_date=date(2022, 11, 25)),
        WalletCard(catalog_id="uob_visa_signature", nickname="UOB VS", holder="Spouse", last4="4444",
                   statement_day=10, annual_fee_date=today + timedelta(days=200), approved_date=date(2024, 6, 20),
                   custom_max_spend=1500),
        WalletCard(catalog_id="citi_premiermiles", nickname="Citi PM", holder="Me", last4="5555",
                   statement_day=25, annual_fee_date=today + timedelta(days=90), approved_date=date(2021, 3, 1)),
    ]
    repo.upsert_many(cards)
    best = {"5411": 2, "5814": 1, "4121": 1, "5262": 1, "5651": 0, "5812": 2, "5541": 3, "4814": 4,
            "4722": 1, "5912": 2}
    rng = random.Random(7)
    txns = []
    for back in range(150, -1, -1):
        d = today - timedelta(days=back)
        for _ in range(rng.choice([0, 1, 1, 2, 3])):
            m, mcc, ch, lo, hi, fx = rng.choice(PURCHASES)
            if mcc == "4722" and rng.random() > 0.15:
                continue
            card = cards[best[mcc]] if rng.random() > 0.2 else rng.choice(cards)
            amt = round(rng.uniform(lo, hi), 2)
            posted = back > 4
            t = Transaction(txn_date=d, amount=amt, merchant=m, card_id=card.id, mcc=mcc, channel=ch,
                            foreign_currency=fx, spent_by=card.holder, mcc_confirmed=back > 30,
                            status="posted" if posted else "pending",
                            posted_date=add_business_days(d, rng.choice([1, 1, 2, 2, 3])) if posted else None)
            txns.append(t)
    repo.upsert_many(txns)
    repo.upsert(FeeEvent(card_id=cards[1].id, fee_date=date(2025, 5, 1), outcome="waived",
                         resolved_on=date(2025, 5, 3), channel="app / digibot"))
    print(f"Wrote {len(cards)} cards and {len(txns)} transactions to {folder}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "demo_data")
