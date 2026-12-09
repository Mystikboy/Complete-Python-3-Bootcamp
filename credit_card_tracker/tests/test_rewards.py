from datetime import date

from conftest import make_engine, txn

from tracker.ledger import Purchase
from tracker.models import WalletCard
from tracker.reference import catalog_raw, load_catalog, validate_card_yaml
from tracker.thresholds import card_thresholds


def test_every_catalog_card_parses():
    cat = load_catalog()
    assert {"citi_rewards", "dbs_wwmc", "uob_preferred_visa", "generic"} <= set(cat)
    for terms in cat.values():
        assert terms.window_basis in ("posting_date", "transaction_date")
        assert terms.sources or terms.id == "generic"


def test_citi_rewards_classification(catalog):
    t = catalog["citi_rewards"]
    assert t.classify(Purchase(100, "Zalora", "5651", "online"))[0] == "bonus"
    assert t.classify(Purchase(100, "Uniqlo", "5651", "in_person"))[0] == "bonus"
    # online travel and in-app wallet payments: base only
    assert t.classify(Purchase(100, "Agoda", "4722", "online"))[0] == "base"
    assert t.classify(Purchase(100, "Deliveroo", "5814", "online_mobile_wallet"))[0] == "base"
    # top-ups excluded
    assert t.classify(Purchase(100, "GrabPay", "6540", "online"))[0] == "excluded"


def test_cap_splits_bonus_and_base(citi):
    txns = [
        txn(citi, date(2026, 11, 20), 900, mcc="5651", channel="online", status="posted",
            posted_date=date(2026, 11, 21)),
        txn(citi, date(2026, 11, 25), 200, mcc="5651", channel="online", status="posted",
            posted_date=date(2026, 11, 26)),
    ]
    eng = make_engine([citi], txns)
    first, second = eng.ledgers["citi"].results
    assert first.reward == 3600  # 900 x 4
    assert second.bonus_spend == 100 and second.base_spend == 100
    assert second.reward == 100 * 4 + 100 * 0.4
    caps = [t for t in card_thresholds(eng, "citi") if t.kind == "cap"]
    assert caps[0].used == 1100 and caps[0].status == "full"


def test_posting_date_decides_window(citi):
    # bought on the statement date, posts two days later -> next statement month
    t = txn(citi, date(2026, 12, 15), 50, mcc="5651", channel="online", status="posted",
            posted_date=date(2026, 12, 17))
    eng = make_engine([citi], [t], today=date(2026, 12, 20))
    r = eng.ledgers["citi"].results[0]
    assert eng.ledgers["citi"].period("statement_month", r.basis).end == date(2027, 1, 15)


def test_dbs_block_rounding_and_transaction_date_basis(dbs):
    eng = make_engine([dbs], [txn(dbs, date(2026, 11, 30), 9.99, mcc="5999", channel="online")])
    r = eng.ledgers["dbs"].results[0]
    assert r.reward == 20  # one S$5 block x 4 mpd
    assert r.basis == date(2026, 11, 30)  # DBS WWMC: transaction date, even if it posts in Dec


def test_uob_visa_signature_minimum_spend(uobvs):
    d = date(2026, 11, 20)
    below = [txn(uobvs, d, 600, mcc="5812", foreign=True, status="posted", posted_date=d)]
    eng = make_engine([uobvs], below)
    assert eng.ledgers["uobvs"].results[0].status == "bonus_min_unmet"
    assert eng.ledgers["uobvs"].results[0].reward == 600 * 0.4

    met = below + [txn(uobvs, d, 500, mcc="5812", foreign=True, status="posted", posted_date=d)]
    eng = make_engine([uobvs], met)
    rewards = [r.reward for r in eng.ledgers["uobvs"].results]
    assert rewards == [2400, 2000]  # all 1,100 FCY at 4 mpd once the S$1,000 minimum is met


def test_advisor_ranks_bonus_card_first(citi, dbs):
    eng = make_engine([citi, dbs], [])
    ranked = eng.advise(Purchase(100, "Zalora", "5651", "online"), date(2026, 12, 7))
    assert ranked[0].status == "bonus" and ranked[0].reward == 400
    # an excluded purchase ranks last and says why
    ranked = eng.advise(Purchase(100, "GrabPay top up", "6540", "online"), date(2026, 12, 7))
    assert all(e.status == "excluded" for e in ranked)
    assert "excluded" in ranked[0].warnings[0]


def test_advisor_warns_near_cutoff(citi):
    # Fri 11 Dec online: typically posts Tue 15 (statement date), late case Wed 16 -> next cycle
    eng = make_engine([citi], [], today=date(2026, 12, 11))
    ev = eng.ledgers["citi"].evaluate(Purchase(100, "Zalora", "5651", "online"), date(2026, 12, 11))
    assert ev.window.end == date(2026, 12, 15) and ev.window_late.end == date(2027, 1, 15)
    assert any("next window" in w and "No purchase date left" in w for w in ev.warnings)
    early = make_engine([citi], [], today=date(2026, 12, 9)).ledgers["citi"]
    ev9 = early.evaluate(Purchase(100, "Zalora", "5651", "online"), date(2026, 12, 11))
    assert any("Buy by Thu 10 Dec" in w for w in ev9.warnings)  # 10 Dec + 3 business days = 15 Dec
    # Mon 14 Dec: certain to post after the statement date -> told it counts next cycle
    ev = eng.ledgers["citi"].evaluate(Purchase(100, "Zalora", "5651", "online"), date(2026, 12, 14))
    assert ev.window.key == ev.window_late.key and "next window" in ev.info[0]


def test_advisor_partial_cap_and_minimum_messages(uobvs):
    d = date(2026, 11, 20)
    eng = make_engine([uobvs], [txn(uobvs, d, 300, foreign=True, status="posted", posted_date=d)])
    ev = eng.ledgers["uobvs"].evaluate(Purchase(200, "Tokyo cafe", "5812", "in_person", True), d)
    assert ev.status == "bonus_min_unmet"
    assert ev.potential_reward == 800 and ev.reward == 80
    assert any("S$500.00 more" in w for w in ev.warnings)
    assert ev.fx_fee == 6.5


def test_refund_reduces_cap_usage(citi):
    d = date(2026, 11, 20)
    eng = make_engine([citi], [
        txn(citi, d, 800, mcc="5651", status="posted", posted_date=d),
        txn(citi, date(2026, 11, 22), -300, mcc="5651", status="posted", posted_date=date(2026, 11, 22)),
    ])
    led = eng.ledgers["citi"]
    assert led.results[1].reward == -1200
    period, used, _ = led.cap_status(led.terms.bonuses[0], d)
    assert used == 500


def test_cashback_reward_cap():
    card = WalletCard(catalog_id="citi_cashback", nickname="CB", id="cb", statement_day=1)
    d = date(2026, 11, 10)
    txns = [txn(card, d, 1500, mcc="5541", status="posted", posted_date=d)]
    eng = make_engine([card], txns)
    r = eng.ledgers["cb"].results[0]
    # 8% of 1,500 = 120 but bonus capped at S$80; remainder at 0.25%
    assert round(r.reward, 2) == round(80 + (1500 - 1000) * 0.0025, 2)


def test_selection_required_category():
    card = WalletCard(catalog_id="uob_ladys", nickname="Lady", id="l", statement_day=1,
                      selected_categories=["dining"])
    eng = make_engine([card], [])
    assert eng.ledgers["l"].evaluate(Purchase(100, "x", "5812"), date(2026, 12, 7)).status == "bonus"
    assert eng.ledgers["l"].evaluate(Purchase(100, "x", "5651"), date(2026, 12, 7)).status == "base"


def test_user_override_and_validation():
    raw = catalog_raw()["cards"]["citi_rewards"]
    raw = dict(raw, annual_fee=0)
    cat = load_catalog({"citi_rewards": raw})
    assert cat["citi_rewards"].annual_fee == 0 and cat["citi_rewards"].overridden
    try:
        validate_card_yaml("x", "name: Bad\nwindow_basis: sometime\n")
    except ValueError as exc:
        assert "window_basis" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def test_statement_spend_is_counted_once(citi):
    citi.custom_max_spend = 1000
    eng = make_engine([citi], [txn(citi, date(2026, 12, 1), 300)])
    led = eng.ledgers["citi"]
    key = ("statement_month", led.period("statement_month", date(2026, 12, 5)).key)
    assert led.spend_by_period[key] == 300
    from tracker.thresholds import card_thresholds
    limit = next(t for t in card_thresholds(eng, "citi") if t.kind == "custom_max")
    assert limit.used == 300
