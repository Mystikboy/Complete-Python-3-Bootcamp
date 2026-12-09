// Node side of the phone-engine parity test: reads {today, data} JSON on stdin,
// runs phone/engine.js and prints the same summary tests/phone_parity.py builds.
const path = require('path');
const E = require(path.join(__dirname, '..', 'phone', 'engine.js'));

const PURCHASES = [
  [120.0, 'Shopee', '5262', 'online', false], [85.5, 'Din Tai Fung', '5812', 'mobile_contactless', false],
  [640.0, 'Agoda', '4722', 'online', true], [450.0, 'Uniqlo', '5651', 'in_person', false],
  [95.0, 'Shell', '5541', 'contactless_card', false], [1200.0, 'Courts', '5732', 'in_person', false],
  [60.0, 'Town Council', '9399', 'online', false], [32.4, 'Grab rides', '4121', 'online', false],
  [1000.0, 'Marriott Tokyo', '3509', 'in_person', true], [210.0, 'Sephora', '5977', 'mobile_contactless', false],
  [380.0, 'Sheng Siong', '5411', 'in_person', false], [25.0, 'Toast Box', '5814', 'in_person', false],
];
const MERCHANTS = ['Starbucks Raffles Place', 'SINGAPORE AIRLINES', 'Grab*Food', 'NTUC FairPrice Xtra',
  'Unknown Dental Clinic Pte Ltd', 'Hilton Garden Inn', 'some random thing', 'Shopee SG', 'AXS top up', 'My saved cafe'];
const SEARCHES = ['hotel', '5411', 'taxi', 'airline'];

const f = x => (x === null || x === undefined ? null : E.pyRound(Number(x), 6));
const iso = E.iso;
const p = q => [q.kind, q.key, iso(q.start), iso(q.end), q.label];
const th = t => [t.card_id, t.kind, t.label, p(t.period), f(t.used), f(t.limit), f(t.pending), f(t.at_risk), t.status, t.note];

function live(rows) { return (rows || []).filter(r => !r.deleted); }
function run(today, data) {
  const settings = Object.assign({}, ...(data.settings || []));
  const overrides = {};
  for (const d of live(data.card_overrides)) overrides[d.id] = d.card || {};
  const eng = new E.Engine({ wallet: live(data.wallet), transactions: live(data.transactions), settings, overrides, today });
  const fees = live(data.fee_events).map(E.normFee);
  const t0 = eng.today;
  const out = { today };
  out.txns = {};
  for (const led of Object.values(eng.ledgers)) for (const r of led.results)
    out.txns[r.txn.id] = [r.status, r.rule ? r.rule.id : null, iso(r.basis), iso(r.basis_late), f(r.bonus_spend), f(r.base_spend),
      f(r.reward), r.provisional, r.window_risk, r.note, iso(r.posting.typical), iso(r.posting.late), r.posting.lag.source];
  out.thresholds = E.allThresholds(eng).map(th);
  out.last_window = Object.fromEntries(eng.activeCards().map(c => [c.id, E.lastWindowSummary(eng, c.id).map(th)]));
  out.advice = [];
  PURCHASES.forEach(([amount, merchant, mcc, channel, fx], i) => {
    const d = t0 + i * 3 - 6;
    for (const holder of [null, 'Spouse']) {
      out.advice.push(eng.advise({ amount, merchant, mcc, channel, foreign_currency: fx }, d, holder).map(e => [
        e.card.id, e.status, e.rule ? e.rule.id : null, f(e.reward), f(e.potential_reward), f(e.value), f(e.net_value), f(e.fx_fee),
        f(e.bonus_spend), f(e.cap_headroom), p(e.window), p(e.window_late), iso(e.posting.typical), iso(e.posting.late),
        e.mins.map(m => [m.label, f(m.current), f(m.after), m.met]), e.warnings, e.good, e.info]));
    }
  });
  const [y, m] = E.parts(t0);
  const mk = (yy, mm) => { const i = yy * 12 + mm - 1; return `${Math.floor(i / 12)}-${String(i % 12 + 1).padStart(2, '0')}`; };
  for (const [key, month] of [['budget', null], ['budget_prev', mk(y, m - 1)], ['budget_next', mk(y, m + 1)]]) {
    const mb = E.monthBudget(eng, month);
    const line = l => [l.name, f(l.budget), f(l.spent), f(l.projected), l.status];
    const obj = o => Object.fromEntries(Object.entries(o).map(([k, v]) => [k, f(v)]));
    out[key] = { month: mb.month, total: line(mb.total), categories: mb.categories.map(line).sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0)),
      by_person: obj(mb.by_person), by_card: obj(mb.by_card), elapsed: mb.days_elapsed, days: mb.days_in_month, safe: f(mb.safe_daily_spend) };
  }
  out.history = E.monthlyHistory(eng).map(([mm, s, b]) => [mm, f(s), f(b)]);
  out.fees = eng.wallet.map(c => { const st = E.annualFeeStatus(eng, fees, c); return [c.id, st.status, st.message, st.tip, st.days_until, f(st.amount), f(st.waiver_rate)]; });
  out.dues = E.paymentDues(eng).map(d => [d.card.id, iso(d.statement_date), iso(d.due_date), d.days_until, f(d.statement_spend), d.status]);
  out.review = E.reviewCards(eng, fees).map(r => [r.card.id, r.recommendation, r.reasons, r.months_held, r.txn_count, f(r.spend), f(r.reward),
    f(r.value), f(r.incremental_value), f(r.net_value), r.cap_full_windows, f(r.overflow_spend), r.min_missed_windows]);
  out.suggest = E.suggestAdditions(eng).map(s => [s.terms.id, f(s.extra_value), f(s.annual_fee), f(s.moved_spend)]);
  out.alerts = E.collectAlerts(eng, fees).map(a => [a.level, a.title, a.detail, a.card_id, a.kind]);
  const maps = live(data.merchant_mcc);
  out.mcc = Object.fromEntries(MERCHANTS.map(mm => [mm, E.mccLookup(mm, maps).map(c => [c.mcc, c.description, c.confidence, c.source, c.note])]));
  out.search = Object.fromEntries(SEARCHES.map(q => [q, E.searchMcc(q)]));
  out.ics = E.buildCalendar(eng).split('\r\n').filter(l => !l.startsWith('DTSTAMP'));
  return out;
}

let input = '';
process.stdin.on('data', c => (input += c));
process.stdin.on('end', () => {
  const { today, data } = JSON.parse(input);
  process.stdout.write(JSON.stringify(run(today, data)));
});
