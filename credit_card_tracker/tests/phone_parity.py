"""Shared helpers for the phone-engine parity test (tests/test_phone_parity.py).

Builds a realistic data set (the demo seed plus cards that exercise every rule
type), runs the Python engine on it and boils the results down to plain JSON.
tests/phone_parity.js does the same with phone/engine.js; the test compares.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

from tracker.alerts import collect_alerts
from tracker.budget import month_budget, monthly_history
from tracker.engine import Engine
from tracker.fees import annual_fee_status, payment_dues
from tracker.ics import build_calendar
from tracker.ledger import Purchase
from tracker.mcc_lookup import lookup, search_mcc_table
from tracker.models import FeeEvent, MerchantMapping, Transaction, WalletCard
from tracker.repository import Repository
from tracker.review import review_cards, suggest_additions
from tracker.storage import LocalFolderStorage
from tracker.thresholds import all_thresholds, last_window_summary

PURCHASES = [  # amount, merchant, mcc, channel, foreign
    (120.0, "Shopee", "5262", "online", False),
    (85.5, "Din Tai Fung", "5812", "mobile_contactless", False),
    (640.0, "Agoda", "4722", "online", True),
    (450.0, "Uniqlo", "5651", "in_person", False),
    (95.0, "Shell", "5541", "contactless_card", False),
    (1200.0, "Courts", "5732", "in_person", False),
    (60.0, "Town Council", "9399", "online", False),
    (32.4, "Grab rides", "4121", "online", False),
    (1000.0, "Marriott Tokyo", "3509", "in_person", True),
    (210.0, "Sephora", "5977", "mobile_contactless", False),
    (380.0, "Sheng Siong", "5411", "in_person", False),
    (25.0, "Toast Box", "5814", "in_person", False),
]
MERCHANTS = ["Starbucks Raffles Place", "SINGAPORE AIRLINES", "Grab*Food", "NTUC FairPrice Xtra",
             "Unknown Dental Clinic Pte Ltd", "Hilton Garden Inn", "some random thing", "Shopee SG",
             "AXS top up", "My saved cafe"]
SEARCHES = ["hotel", "5411", "taxi", "airline"]


def seed(folder: Path, today: date) -> Repository:
    import scripts.seed_demo as demo

    demo.main(str(folder), today)
    repo = Repository(LocalFolderStorage(str(folder)))
    extra = [
        WalletCard(catalog_id="uob_ladys", nickname="Lady's", holder="Spouse", last4="6666", statement_day=28,
                   selected_categories=["dining"], annual_fee_date=today + timedelta(days=12),
                   approved_date=today - timedelta(days=70), welcome_min_spend=800,
                   welcome_deadline=today + timedelta(days=20), welcome_reward="S$150 cashback"),
        WalletCard(catalog_id="citi_cashback", nickname="Citi CB", holder="Me", last4="7777", statement_day=1,
                   custom_min_spend=500, credit_limit=3000, annual_fee_date=today - timedelta(days=60),
                   approved_date=date(2020, 2, 29)),
        WalletCard(catalog_id="maybank_xl_rewards", nickname="XL", holder="", statement_day=31,
                   payment_due_days=21, approved_date=date(2023, 8, 31)),
        WalletCard(catalog_id="hsbc_revolution", nickname="Revo", holder="Me", last4="8888", statement_day=12,
                   selected_categories=["dining"], annual_fee_amount=0, annual_fee_date=today + timedelta(days=5)),
        WalletCard(catalog_id="citi_cashback_plus", nickname="CB+", holder="Spouse", statement_day=18,
                   annual_fee_date=today + timedelta(days=30), approved_date=date(2025, 1, 1)),
        # spend tiers, a monthly fee, a debit card, an FCY cap, spend caps, transaction-date windows
        WalletCard(catalog_id="maybank_fnf", nickname="F&F", holder="Spouse", statement_day=3,
                   selected_categories=["dining", "groceries", "commute"], approved_date=date(2024, 5, 5)),
        WalletCard(catalog_id="dcs_ultimate", nickname="DCS", holder="Me", statement_day=9,
                   approved_date=today - timedelta(days=400)),
        WalletCard(catalog_id="mari_credit_card", nickname="Mari", holder="Me", statement_day=27),
        WalletCard(catalog_id="dbs_travellah", nickname="TravelLah", holder="Spouse", statement_day=1),
        WalletCard(catalog_id="dbs_live_fresh", nickname="Live Fresh", holder="Me", statement_day=14,
                   annual_fee_date=today + timedelta(days=40)),
        WalletCard(catalog_id="maybank_xl_cashback", nickname="XL CB", holder="Spouse", statement_day=20,
                   approved_date=date(2025, 9, 9)),
    ]
    repo.upsert_many(extra)
    plan = [  # card index, days back, amount, merchant, mcc, channel, foreign, posted lag
        (0, 40, 45.0, "Haidilao", "5812", "mobile_contactless", False, 2),
        (0, 9, 260.0, "Burnt Ends", "5812", "in_person", False, 1),
        (0, 1, 180.0, "Jumbo Seafood", "5812", "mobile_contactless", False, None),
        (0, 0, -45.0, "Haidilao refund", "5812", "mobile_contactless", False, None),
        (1, 50, 400.0, "Shell", "5541", "contactless_card", False, 3),
        (1, 20, 300.0, "Cold Storage", "5411", "in_person", False, 1),
        (1, 12, 650.0, "NTUC FairPrice", "5411", "mobile_contactless", False, 2),
        (1, 3, 75.25, "Shell", "5541", "contactless_card", False, None),
        (1, 2, 199.99, "Town Council", "9399", "online", False, None),
        (2, 33, 900.0, "Courts", "5732", "in_person", False, 2),
        (2, 6, 1250.0, "Singapore Airlines", "3005", "online", True, 3),
        (2, 0, 80.0, "Klook", "4722", "online", False, None),
        (3, 15, 128.8, "Sushi Tei", "5812", "contactless_card", False, 1),
        (3, 4, 333.33, "Lazada", "5262", "online", False, None),
        (4, 7, 42.42, "Watsons", "5912", "mobile_contactless", False, 1),
        (5, 45, 900.0, "Din Tai Fung", "5812", "in_person", False, 2),
        (5, 44, 800.0, "Sheng Siong", "5411", "in_person", False, 1),
        (5, 20, 300.0, "Grab", "4121", "online", False, 1),
        (5, 10, 450.0, "Cold Storage", "5411", "mobile_contactless", False, 1),
        (5, 2, 120.0, "Paradise Dynasty", "5812", "in_person", False, None),
        (6, 70, 30.0, "Kopitiam", "5814", "contactless_card", False, 1),
        (6, 35, 900.0, "Courts", "5732", "in_person", False, 2),
        (6, 8, 30.0, "Starbucks", "5814", "contactless_card", False, 1),
        (6, 7, 25.0, "Cheers", "5499", "contactless_card", False, 1),
        (6, 5, 60.0, "Guardian", "5912", "contactless_card", False, 1),
        (6, 3, 40.0, "AXS top up", "5999", "online", False, None),
        (7, 12, 1300.0, "Tokyo Hotel", "7011", "in_person", True, 3),
        (7, 9, 400.0, "Uniqlo Tokyo", "5651", "in_person", True, 3),
        (7, 4, 85.0, "Kopitiam", "5814", "contactless_card", False, None),
        (8, 11, 200.0, "Osaka 7-Eleven", "5499", "in_person", True, 3),
        (9, 25, 700.0, "Zalora", "5651", "online", False, 2),
        (9, 15, 250.0, "Gojek", "4121", "online", False, 1),
        (9, 1, 90.0, "Popular", "5942", "in_person", False, None),
        (10, 14, 450.0, "Klook", "4722", "online", False, 2),
        (10, 6, 120.0, "Golden Village", "7832", "online", False, 1),
        (10, 0, 35.0, "Toast Box", "5814", "in_person", False, None),
    ]
    txns = []
    for idx, back, amt, merchant, mcc, ch, fx, lag in plan:
        d = today - timedelta(days=back)
        posted = lag is not None
        from tracker.posting import add_business_days

        txns.append(Transaction(txn_date=d, amount=amt, merchant=merchant, card_id=extra[idx].id, mcc=mcc, channel=ch,
                                foreign_currency=fx, spent_by=extra[idx].holder or "Me",
                                status="posted" if posted else "pending",
                                posted_date=add_business_days(d, lag) if posted else None,
                                created_at=f"2026-01-01T00:00:{len(txns):02d}"))
    txns.append(Transaction(txn_date=today - timedelta(days=2), amount=55.0, merchant="Hawker cash", card_id="",
                            mcc="5814", spent_by="Spouse", created_at="2026-01-01T00:01:00"))
    txns.append(Transaction(txn_date=today - timedelta(days=5), amount=900.0, merchant="Rent share", card_id="",
                            category="Bills & Utilities", exclude_from_budget=True, created_at="2026-01-01T00:01:01"))
    repo.upsert_many(txns)
    repo.upsert(FeeEvent(card_id=extra[1].id, fee_date=extra[1].annual_fee_date, outcome="pending"))
    repo.upsert(FeeEvent(card_id=extra[0].id, fee_date=date(2025, 1, 1), outcome="paid", resolved_on=date(2025, 1, 9)))
    repo.upsert(MerchantMapping(merchant_key="my saved cafe", mcc="5814", source="confirmed"))
    repo.upsert(MerchantMapping(merchant_key="grab", mcc="4121", source="ai", notes="rides"))
    settings = repo.settings()
    settings["month_overrides"] = {today.strftime("%Y-%m"): 5200}
    repo.save_settings(settings)
    return repo


def _f(x):
    return None if x is None else round(float(x), 6)


def _p(p):
    return [p.kind, p.key, p.start.isoformat(), p.end.isoformat(), p.label]


def _th(t):
    return [t.card_id, t.kind, t.label, _p(t.period), _f(t.used), _f(t.limit), _f(t.pending), _f(t.at_risk), t.status, t.note]


def dump(repo: Repository, today: date) -> dict:
    eng = Engine.from_repo(repo, today)
    fees = repo.fee_events()
    out: dict = {"today": today.isoformat()}
    out["txns"] = {}
    for led in eng.ledgers.values():
        for r in led.results:
            out["txns"][r.txn.id] = [r.status, r.rule.id if r.rule else None, r.basis.isoformat(), r.basis_late.isoformat(),
                                     _f(r.bonus_spend), _f(r.base_spend), _f(r.reward), r.provisional, r.window_risk, r.note,
                                     r.posting.typical.isoformat(), r.posting.late.isoformat(), r.posting.lag.source]
    out["thresholds"] = [_th(t) for t in all_thresholds(eng)]
    out["last_window"] = {c.id: [_th(t) for t in last_window_summary(eng, c.id)] for c in eng.active_cards()}
    out["advice"] = []
    for i, (amt, merchant, mcc, ch, fx) in enumerate(PURCHASES):
        d = today + timedelta(days=i * 3 - 6)
        for holder in (None, "Spouse"):
            evs = eng.advise(Purchase(amt, merchant, mcc, ch, fx), d, holder)
            out["advice"].append([[e.card.id, e.status, e.rule.id if e.rule else None, _f(e.reward), _f(e.potential_reward),
                                   _f(e.value), _f(e.net_value), _f(e.fx_fee), _f(e.bonus_spend), _f(e.cap_headroom),
                                   _p(e.window), _p(e.window_late), e.posting.typical.isoformat(), e.posting.late.isoformat(),
                                   [[m.label, _f(m.current), _f(m.after), m.met] for m in e.mins],
                                   e.warnings, e.good, e.info] for e in evs])
    for key, month in (("budget", None), ("budget_prev", (today.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")),
                       ("budget_next", (today.replace(day=28) + timedelta(days=10)).strftime("%Y-%m"))):
        mb = month_budget(eng, month)
        line = lambda l: [l.name, _f(l.budget), _f(l.spent), _f(l.projected), l.status]  # noqa: E731
        out[key] = {"month": mb.month, "total": line(mb.total),
                    "categories": sorted((line(l) for l in mb.categories), key=lambda x: x[0]),
                    "by_person": {k: _f(v) for k, v in mb.by_person.items()},
                    "by_card": {k: _f(v) for k, v in mb.by_card.items()},
                    "elapsed": mb.days_elapsed, "days": mb.days_in_month, "safe": _f(mb.safe_daily_spend)}
    out["history"] = [[m, _f(s), _f(b)] for m, s, b in monthly_history(eng)]
    out["fees"] = []
    for c in eng.wallet:
        st = annual_fee_status(eng, fees, c)
        out["fees"].append([c.id, st.status, st.message, st.tip, st.days_until, _f(st.amount), _f(st.waiver_rate)])
    out["dues"] = [[d.card.id, d.statement_date.isoformat(), d.due_date.isoformat(), d.days_until, _f(d.statement_spend), d.status]
                   for d in payment_dues(eng)]
    out["review"] = [[r.card.id, r.recommendation, r.reasons, r.months_held, r.txn_count, _f(r.spend), _f(r.reward), _f(r.value),
                      _f(r.incremental_value), _f(r.net_value), r.cap_full_windows, _f(r.overflow_spend), r.min_missed_windows]
                     for r in review_cards(eng, fees)]
    out["suggest"] = [[s.terms.id, _f(s.extra_value), _f(s.annual_fee), _f(s.moved_spend)] for s in suggest_additions(eng)]
    out["alerts"] = [[a.level, a.title, a.detail, a.card_id, a.kind] for a in collect_alerts(eng, fees)]
    maps = repo.merchant_mappings()
    out["mcc"] = {m: [[c.mcc, c.description, c.confidence, c.source, c.note] for c in lookup(m, maps)] for m in MERCHANTS}
    out["search"] = {q: [list(r) for r in search_mcc_table(q)] for q in SEARCHES}
    out["ics"] = [ln for ln in build_calendar(eng).split("\r\n") if not ln.startswith("DTSTAMP")]
    return out


def export(repo: Repository) -> dict:
    data = repo.export_all()
    return json.loads(json.dumps(data, default=str))
