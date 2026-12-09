from datetime import date

from conftest import make_engine, txn

from tracker.ai_lookup import _parse
from tracker.alerts import collect_alerts
from tracker.budget import month_budget
from tracker.fees import annual_fee_status, payment_dues, record_fee_outcome
from tracker.ics import build_calendar
from tracker.importer import parse_amount
from tracker.mcc_lookup import lookup, search_mcc_table
from tracker.models import MerchantMapping, WalletCard
from tracker.review import review_cards, suggest_additions


def test_mcc_lookup_layers():
    assert lookup("GRAB*GRABFOOD SINGAPORE")[0].mcc == "5814"
    assert lookup("Grab Holdings")[0].mcc == "4121"
    hotel = [c.mcc for c in lookup("Marriott Tokyo")]
    assert "3509" in hotel and "7011" in hotel
    assert lookup("Joe's Ramen House")[0].mcc == "5812"
    mine = [MerchantMapping(merchant_key="joe's ramen house", mcc="5814", source="confirmed")]
    first = lookup("Joe's Ramen House", mine)[0]
    assert (first.mcc, first.confidence) == ("5814", "confirmed")
    assert "5411" in [m for m, _ in search_mcc_table("supermarket")]


def test_annual_fee_lifecycle(citi):
    citi.annual_fee_date = date(2026, 12, 20)
    eng = make_engine([citi], [])
    st = annual_fee_status(eng, [], citi)
    assert st.status == "upcoming" and st.amount == 196.20
    ev = record_fee_outcome(citi, "waived", date(2026, 12, 22))
    assert citi.annual_fee_date == date(2027, 12, 20) and ev.fee_date == date(2026, 12, 20)
    citi.annual_fee_date = date(2026, 11, 20)
    assert annual_fee_status(make_engine([citi], []), [], citi).status == "billed"


def test_payment_due_dates(citi):
    eng = make_engine([citi], [], today=date(2026, 12, 7))
    due = payment_dues(eng)[0]
    # statement 15 Nov + 25 days = 10 Dec
    assert (due.statement_date, due.due_date, due.days_until) == (date(2026, 11, 15), date(2026, 12, 10), 3)


def test_budget_projection(citi):
    txns = [txn(citi, date(2026, 12, 1), 700, mcc="5812"), txn(citi, date(2026, 12, 5), 300, mcc="5411")]
    eng = make_engine([citi], txns, monthly_budget=4000.0)
    mb = month_budget(eng)
    assert mb.total.spent == 1000
    assert round(mb.total.projected) == round(1000 / 7 * 31)
    assert mb.total.status == "trending_over"
    dining = next(c for c in mb.categories if c.name == "Dining")
    assert dining.status == "over"  # 700 vs 600 default


def test_review_flags_unused_and_valuable_cards(citi, dbs):
    unused = WalletCard(catalog_id="uob_prvi_miles", nickname="PRVI", id="prvi", statement_day=5,
                        approved_date=date(2024, 1, 1))
    citi.approved_date = dbs.approved_date = date(2024, 1, 1)
    txns = [txn(citi, date(2026, m, 3), 300, mcc="5651", status="posted", posted_date=date(2026, m, 4))
            for m in range(1, 12)]
    eng = make_engine([citi, dbs, unused], txns)
    reviews = {r.card.id: r for r in review_cards(eng, [])}
    assert reviews["prvi"].recommendation == "DROP"
    assert reviews["citi"].incremental_value > 0
    assert reviews["citi"].recommendation in ("KEEP", "KEEP IF WAIVED")


def test_suggest_additions_finds_a_better_card(citi):
    txns = [txn(citi, date(2026, m, 3), 800, mcc="5812", status="posted", posted_date=date(2026, m, 4))
            for m in range(1, 12)]
    eng = make_engine([citi], txns)
    names = [s.terms.id for s in suggest_additions(eng)]
    assert names  # dining spend earning 0.4 mpd should attract a dining-bonus card


def test_alerts_and_calendar(citi):
    citi.annual_fee_date = date(2026, 12, 20)
    citi.custom_max_spend = 100
    eng = make_engine([citi], [txn(citi, date(2026, 12, 1), 150, mcc="5651", channel="online")])
    alerts = collect_alerts(eng, [])
    kinds = {a.kind for a in alerts}
    assert {"af", "payment", "custom"} <= kinds
    af = next(a for a in alerts if a.kind == "af")
    assert "Card review says" in af.detail  # the keep/drop verdict travels with the fee alert
    assert "review" not in kinds
    assert "review" in {a.kind for a in collect_alerts(make_engine([citi], [], today=date(2027, 1, 4)), [])}
    ics = build_calendar(eng)
    assert ics.startswith("BEGIN:VCALENDAR") and "Annual fee" in ics and "TRIGGER:-P30D" in ics
    assert all(len(line.encode()) <= 75 for line in ics.split("\r\n"))


def test_amount_parsing():
    assert parse_amount("1,234.50") == 1234.5
    assert parse_amount("(12.00)") == -12
    assert parse_amount("12.00 CR") == -12
    assert parse_amount("") is None


def test_ai_answer_parsing():
    r = _parse('Here you go: {"mcc": "5814", "alternatives": ["5812", "abc"], "confidence": "HIGH", '
               '"reasoning": "data points", "sources": ["https://x"]}')
    assert (r.mcc, r.alternatives, r.confidence) == ("5814", ["5812"], "high")
