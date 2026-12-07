from datetime import date

from tracker.models import Transaction, WalletCard
from tracker.periods import period_for
from tracker.posting import (
    PostingEstimator,
    add_business_days,
    business_days_between,
    is_business_day,
)


def test_statement_month_window():
    p = period_for("statement_month", date(2026, 12, 7), statement_day=15)
    assert (p.start, p.end) == (date(2026, 11, 16), date(2026, 12, 15))
    # the day after the statement date starts the next cycle
    p2 = period_for("statement_month", date(2026, 12, 16), statement_day=15)
    assert (p2.start, p2.end) == (date(2026, 12, 16), date(2027, 1, 15))


def test_statement_day_31_clamps_to_month_end():
    p = period_for("statement_month", date(2027, 2, 20), statement_day=31)
    assert p.end == date(2027, 2, 28)
    assert p.start == date(2027, 2, 1)  # day after 31 Jan
    nxt = period_for("statement_month", date(2027, 3, 1), statement_day=31)
    assert (nxt.start, nxt.end) == (date(2027, 3, 1), date(2027, 3, 31))


def test_calendar_and_card_year():
    assert period_for("calendar_month", date(2026, 2, 10)).end == date(2026, 2, 28)
    cy = period_for("card_year", date(2026, 12, 7), anchor=date(2024, 3, 20))
    assert (cy.start, cy.end) == (date(2026, 3, 20), date(2027, 3, 19))
    q = period_for("calendar_quarter", date(2026, 11, 3))
    assert (q.start, q.end, q.key) == (date(2026, 10, 1), date(2026, 12, 31), "2026-Q4")


def test_singapore_holidays_skip_christmas_and_new_year():
    assert not is_business_day(date(2026, 12, 25))  # Christmas, Friday
    assert not is_business_day(date(2026, 12, 26))  # Saturday
    # Thu 24 Dec + 1 business day skips Fri (holiday) + weekend
    assert add_business_days(date(2026, 12, 24), 1) == date(2026, 12, 28)
    # Thu 31 Dec + 1 -> Fri 1 Jan is a holiday -> Mon 4 Jan 2027
    assert add_business_days(date(2026, 12, 31), 1) == date(2027, 1, 4)
    assert business_days_between(date(2026, 12, 24), date(2026, 12, 28)) == 1


def test_estimator_switches_to_your_history_after_five_postings():
    card = WalletCard(catalog_id="citi_rewards", nickname="c", id="c1", statement_day=15)
    est = PostingEstimator([card], [], {"c1": "citi"})
    assert est.lag("c1", "in_person", False).source == "bank estimate"
    history = []
    for i, d in enumerate([date(2026, 11, 2), date(2026, 11, 3), date(2026, 11, 4),
                           date(2026, 11, 9), date(2026, 11, 10)]):
        history.append(Transaction(txn_date=d, amount=10, merchant="x", card_id="c1",
                                   status="posted", posted_date=add_business_days(d, 3)))
    est = PostingEstimator([card], history, {"c1": "citi"})
    lag = est.lag("c1", "in_person", False)
    assert (lag.p50, lag.p90, lag.samples) == (3, 3, 5)
    assert "history" in lag.source
    # online purchases have no history yet -> still the bank estimate
    assert est.lag("c1", "online", False).source == "bank estimate"
