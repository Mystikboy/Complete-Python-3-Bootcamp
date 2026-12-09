"""Cards with spend tiers, monthly fees and debit cards (Maybank F&F, DCS, TravelLah!...)."""

from datetime import date, timedelta

import pytest
from conftest import make_engine, txn

from tracker.alerts import collect_alerts
from tracker.fees import annual_fee_status, payment_dues
from tracker.ledger import Purchase
from tracker.models import WalletCard
from tracker.review import review_cards
from tracker.thresholds import card_thresholds


def posted(card, d, amount, mcc="5999", **kw):
    return txn(card, d, amount, mcc=mcc, status="posted", posted_date=d + timedelta(days=1), **kw)


def fnf_card():
    return WalletCard(catalog_id="maybank_fnf", nickname="F&F", id="fnf", statement_day=1,
                      selected_categories=["dining", "groceries"])


def by_merchant(eng, card_id):
    return {r.txn.merchant: r for r in eng.ledgers[card_id].results}


def test_fnf_spend_tiers_apply_to_the_whole_month():
    c = fnf_card()
    txns = [
        # Sep: S$1,700 in all -> top tier (8% dining, groceries stay 6%), S$30 caps
        posted(c, date(2026, 9, 3), 500, "5812", merchant="sep dining"),
        posted(c, date(2026, 9, 4), 600, "5411", merchant="sep groceries"),
        posted(c, date(2026, 9, 5), 600, merchant="sep other"),
        # Oct: S$900 -> S$800 tier, 6%
        posted(c, date(2026, 10, 3), 300, "5812", merchant="oct dining"),
        posted(c, date(2026, 10, 4), 600, merchant="oct other"),
        # Nov: S$700 -> under the first tier, base 0.22% only
        posted(c, date(2026, 11, 3), 300, "5812", merchant="nov dining"),
        posted(c, date(2026, 11, 4), 400, merchant="nov other"),
    ]
    eng = make_engine([c], txns, today=date(2026, 12, 20))
    r = by_merchant(eng, "fnf")

    sep = r["sep dining"]
    assert (sep.status, sep.rule.id) == ("bonus", "dining_t2")
    assert sep.reward == pytest.approx(30 + 125 * 0.0022, abs=0.01)  # 8% of 500 = 40, capped at 30
    groc = r["sep groceries"]
    assert (groc.rule.id, groc.reward) == ("groceries_t2", pytest.approx(30.0 + 100 * 0.0022, abs=0.01))

    oct_ = r["oct dining"]
    assert (oct_.status, oct_.rule.id, oct_.reward) == ("bonus", "dining_t1", 18.0)

    nov = r["nov dining"]
    assert nov.status == "bonus_min_unmet" and nov.rule.id == "dining_t1"
    assert nov.reward == pytest.approx(0.66)
    assert r["nov other"].status == "base"


def test_fnf_advice_and_thresholds_show_the_tiers():
    c = fnf_card()
    txns = [posted(c, date(2026, 12, 2), 200, "5812", merchant="dinner"),
            posted(c, date(2026, 12, 3), 500, merchant="shopping")]
    eng = make_engine([c], txns, today=date(2026, 12, 14))

    ev = eng.ledgers["fnf"].evaluate(Purchase(150, "Din Tai Fung", "5812"), date(2026, 12, 14))
    assert ev.status == "bonus" and ev.rule.id == "dining_t1" and ev.reward == 9.0
    assert any("S$750.00 more card spend" in i and "8%" in i for i in ev.info)
    assert ev.potential_reward == 12.0

    ths = card_thresholds(eng, "fnf")
    mins = {t.label: (t.used, t.limit) for t in ths if t.kind == "min"}
    assert mins == {"Card minimum spend (S$1,600 tier)": (700, 1600), "Card minimum spend (S$800 tier)": (700, 800)}
    dining_cap = next(t for t in ths if t.kind == "cap" and "Dining" in t.label)
    assert dining_cap.label.endswith("(S$800 tier)") and dining_cap.limit == 20


def test_dcs_monthly_fee_waiver_tracking():
    dcs = WalletCard(catalog_id="dcs_ultimate", nickname="DCS", id="dcs", statement_day=5,
                     approved_date=date(2024, 3, 1))
    txns = [posted(dcs, date(2026, 12, d), 50, merchant=f"buy {d}") for d in range(1, 6)]
    eng = make_engine([dcs], txns, today=date(2026, 12, 24))
    fee = next(t for t in card_thresholds(eng, "dcs") if t.kind == "fee_waiver")
    assert fee.status == "unmet" and (fee.used, fee.limit) == (250, 800)
    assert fee.note.startswith("5 of 8 transactions and S$250 of S$800 spend")
    assert any(a.title.startswith("Avoid the monthly fee") for a in collect_alerts(eng, []))
    st = annual_fee_status(eng, [], dcs)
    assert st.status == "no_fee" and "Monthly fee S$10.90" in st.message
    assert not any(a.kind == "af" for a in collect_alerts(eng, []))

    more = txns + [posted(dcs, date(2026, 12, d), 10, merchant=f"small {d}") for d in (6, 7, 8)]
    fee = next(t for t in card_thresholds(make_engine([dcs], more, today=date(2026, 12, 24)), "dcs")
               if t.kind == "fee_waiver")
    assert fee.status == "met"  # 8 transactions, even though spend is under S$800

    new = WalletCard(catalog_id="dcs_ultimate", nickname="DCS", id="dcs", statement_day=5,
                     approved_date=date(2026, 6, 1))
    assert not [t for t in card_thresholds(make_engine([new], [], today=date(2026, 12, 24)), "dcs")
                if t.kind == "fee_waiver"]  # inside the first 12 free months


def test_dcs_two_percent_cap_and_review_counts_fee_months():
    dcs = WalletCard(catalog_id="dcs_ultimate", nickname="DCS", id="dcs", statement_day=5,
                     approved_date=date(2024, 3, 1))
    txns = [posted(dcs, date(2026, 8, 15), 12000, merchant="big")]  # partial first month: not judged
    txns += [posted(dcs, date(2026, 9, d), 20, merchant=f"sep {d}") for d in range(1, 11)]  # waived (10 txns)
    txns += [posted(dcs, date(2026, 10, d), 100, merchant=f"oct {d}") for d in (3, 4)]  # charged
    txns += [posted(dcs, date(2026, 11, 3), 900, merchant="nov")]  # waived (S$900 spend)
    txns += [posted(dcs, date(2026, 11, 10), 50, merchant="AXS Pte Ltd")]
    eng = make_engine([dcs], txns, today=date(2026, 12, 10))
    r = by_merchant(eng, "dcs")
    assert r["big"].reward == 200.0  # 2% of 12,000 = 240, capped at S$200
    assert r["AXS Pte Ltd"].status == "base" and r["AXS Pte Ltd"].reward == 0
    rv = next(x for x in review_cards(eng, []) if x.card.id == "dcs")
    assert (rv.fee_months_checked, rv.fee_months_charged) == (3, 1)
    assert rv.annual_fee == pytest.approx(10.90)
    assert any("1 of 3 tracked month" in reason for reason in rv.reasons)


def test_debit_card_has_no_bill_and_no_fee():
    tl = WalletCard(catalog_id="dbs_travellah", nickname="TravelLah", id="tl", statement_day=1)
    eng = make_engine([tl], [], today=date(2026, 12, 7))
    assert payment_dues(eng) == []
    st = annual_fee_status(eng, [], tl)
    assert st.status == "no_fee" and st.message.startswith("Debit card")
    assert not any(a.kind in ("af", "payment") for a in collect_alerts(eng, []))
    ev = eng.ledgers["tl"].evaluate(Purchase(500, "Tokyo hotel", "7011", "in_person", True), date(2026, 12, 7))
    assert ev.fx_fee == 0 and ev.reward == 0 and ev.net_value == 0


def test_mari_local_rate_and_foreign_currency_cap():
    mari = WalletCard(catalog_id="mari_credit_card", nickname="Mari", id="mari", statement_day=1)
    txns = [posted(mari, date(2026, 11, 3), 100, "5812", merchant="local"),
            posted(mari, date(2026, 11, 4), 1000, "7011", merchant="fx1", foreign=True),
            posted(mari, date(2026, 11, 5), 800, "7011", merchant="fx2", foreign=True)]
    eng = make_engine([mari], txns, today=date(2026, 12, 7))
    r = by_merchant(eng, "mari")
    assert r["local"].reward == 1.5
    assert r["fx1"].reward == 15.0
    assert (r["fx2"].bonus_spend, r["fx2"].reward) == (500, 7.5)  # S$1,500 cap, nothing beyond it


def test_live_fresh_minimum_and_spend_caps():
    lf = WalletCard(catalog_id="dbs_live_fresh", nickname="Live Fresh", id="lf", statement_day=1)
    txns = [posted(lf, date(2026, 11, 3), 1000, "5311", merchant="shopping"),
            posted(lf, date(2026, 10, 3), 400, "4121", merchant="grab")]
    eng = make_engine([lf], txns, today=date(2026, 12, 7))
    r = by_merchant(eng, "lf")
    assert r["shopping"].bonus_spend == 877 and r["shopping"].reward == pytest.approx(52.62 + 0.37)
    assert r["grab"].status == "bonus_min_unmet" and r["grab"].reward == 1.2


def test_xl_cashback_needs_500_then_pays_5_percent_on_foreign_currency():
    xl = WalletCard(catalog_id="maybank_xl_cashback", nickname="XL", id="xl", statement_day=1)
    txns = [posted(xl, date(2026, 11, 3), 600, "5999", merchant="fx", foreign=True),
            posted(xl, date(2026, 10, 3), 300, "5812", merchant="small month")]
    eng = make_engine([xl], txns, today=date(2026, 12, 7))
    r = by_merchant(eng, "xl")
    assert (r["fx"].status, r["fx"].reward) == ("bonus", 30.0)
    assert r["small month"].status == "bonus_min_unmet" and r["small month"].reward == 0.6
