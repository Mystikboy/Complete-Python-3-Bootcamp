import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker.engine import Engine  # noqa: E402
from tracker.models import DEFAULT_SETTINGS, Transaction, WalletCard  # noqa: E402
from tracker.reference import load_catalog  # noqa: E402


@pytest.fixture
def catalog():
    return load_catalog()


def make_engine(cards, txns, today=date(2026, 12, 7), catalog=None, **settings):
    s = dict(DEFAULT_SETTINGS)
    s.update(settings)
    return Engine(cards, txns, s, catalog or load_catalog(), today)


def txn(card, d, amount, mcc="5812", channel="in_person", foreign=False, merchant="Shop", **kw):
    return Transaction(txn_date=d, amount=amount, merchant=merchant, card_id=card.id, mcc=mcc,
                       channel=channel, foreign_currency=foreign, **kw)


@pytest.fixture
def citi():
    return WalletCard(catalog_id="citi_rewards", nickname="Citi Rewards", id="citi", statement_day=15)


@pytest.fixture
def dbs():
    return WalletCard(catalog_id="dbs_wwmc", nickname="WWMC", id="dbs", statement_day=20)


@pytest.fixture
def uobvs():
    return WalletCard(catalog_id="uob_visa_signature", nickname="UOB VS", id="uobvs", statement_day=10)
