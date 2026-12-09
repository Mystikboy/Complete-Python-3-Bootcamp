/* Card tracker engine - a line-by-line port of the Python package in ../tracker.
 * Pure functions and classes, no DOM: runs in the page and in Node (for the
 * parity test that checks it gives the same answers as the Python engine).
 * Dates are whole day numbers (days since 1970-01-01, UTC) internally and
 * "YYYY-MM-DD" strings in stored records.
 */
(function (g) {
'use strict';
const DATA = g.TRACKER_DATA || (typeof require !== 'undefined' ? require('./data.js') : null);
const EPS = 1e-9;
const DAY = 864e5;

// ---------------------------------------------------------------- numbers
// Python's round(): half-to-even on the exact binary value.
function pyRound(x, nd = 0) {
  if (!isFinite(x) || x === 0) return x;
  const neg = x < 0;
  const s = Math.abs(x).toFixed(100);
  const [ip, fp] = s.split('.');
  const keep = fp.slice(0, nd), rest = fp.slice(nd);
  const digits = ip + keep;
  const first = rest[0] || '0';
  const tail = rest.slice(1).replace(/0+$/, '');
  const last = +digits[digits.length - 1];
  const up = first > '5' || (first === '5' && (tail.length > 0 || last % 2 === 1));
  const n = Number(BigInt(digits) + (up ? 1n : 0n));
  return (neg ? -1 : 1) * n / 10 ** nd;
}
// Python float floor division a // b (CPython algorithm), for positive b.
function floorDiv(a, b) {
  const mod = a % b;
  let div = (a - mod) / b;
  let fl = Math.floor(div);
  if (div - fl > 0.5) fl += 1;
  return fl;
}
function money(x, nd = 2) {
  const v = pyRound(Math.abs(x), nd);
  const [i, f] = v.toFixed(nd).split('.');
  const body = i.replace(/\B(?=(\d{3})+(?!\d))/g, ',') + (f ? '.' + f : '');
  return (x < 0 && v !== 0 ? '-' : '') + 'S$' + body;
}
function num(x, nd = 0) { return money(x, nd).replace('S$', ''); }
function pyFloat(x) { return Number.isInteger(x) ? x.toFixed(1) : String(x); }
function median(v) {
  const s = [...v].sort((a, b) => a - b), n = s.length, m = n >> 1;
  return n % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
}

// ---------------------------------------------------------------- dates
const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const WD = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
const pad = n => String(n).padStart(2, '0');
function dn(v) {
  if (v === null || v === undefined || v === '') return null;
  if (typeof v === 'number') return v;
  const [y, m, d] = String(v).slice(0, 10).split('-').map(Number);
  return Date.UTC(y, m - 1, d) / DAY;
}
function parts(n) { const t = new Date(n * DAY); return [t.getUTCFullYear(), t.getUTCMonth() + 1, t.getUTCDate()]; }
function iso(n) { if (n === null || n === undefined) return null; const [y, m, d] = parts(n); return `${y}-${pad(m)}-${pad(d)}`; }
function dim(y, m) { return new Date(Date.UTC(y, m, 0)).getUTCDate(); }
function clampDay(y, m, d) { return Date.UTC(y, m - 1, Math.min(d, dim(y, m))) / DAY; }
function addMonths(y, m, delta) { const i = y * 12 + (m - 1) + delta; return [Math.floor(i / 12), ((i % 12) + 12) % 12 + 1]; }
function dow(n) { return new Date(n * DAY).getUTCDay(); }
function fmt(n, pat) {
  const [y, m, d] = parts(n);
  return pat.replace(/%([Ymdba])/g, (_, c) => ({ Y: y, m: pad(m), d: pad(d), b: MON[m - 1], a: WD[dow(n)] }[c]));
}
function todayLocal() { const t = new Date(); return Date.UTC(t.getFullYear(), t.getMonth(), t.getDate()) / DAY; }
function addYears(n, years) { const [y, m, d] = parts(n); return clampDay(y + years, m, d); }

// ---------------------------------------------------------------- periods
const PERIODS = ['calendar_month', 'statement_month', 'calendar_quarter', 'card_year', 'calendar_year'];
const PERIOD_LABELS = { calendar_month: 'Calendar month', statement_month: 'Statement month',
  calendar_quarter: 'Calendar quarter', card_year: 'Card year', calendar_year: 'Calendar year' };
function mkPeriod(kind, key, start, end) {
  return { kind, key, start, end,
    get label() {
      if (kind === 'calendar_month') return fmt(start, '%b %Y');
      if (parts(start)[0] === parts(end)[0]) return `${fmt(start, '%d %b')} - ${fmt(end, '%d %b %Y')}`;
      return `${fmt(start, '%d %b %Y')} - ${fmt(end, '%d %b %Y')}`;
    },
    contains(d) { return start <= d && d <= end; },
    daysLeft(today) { return Math.max(end - today, 0); } };
}
function periodFor(kind, d, statementDay, anchor) {
  const [y, m] = parts(d);
  if (kind === 'calendar_month') return mkPeriod(kind, `${y}-${pad(m)}`, clampDay(y, m, 1), clampDay(y, m, 31));
  if (kind === 'statement_month') {
    const sd = parseInt(statementDay || 1, 10);
    let close = clampDay(y, m, sd);
    if (d > close) { const [ny, nm] = addMonths(y, m, 1); close = clampDay(ny, nm, sd); }
    const [cy, cm] = parts(close);
    const [py, pm] = addMonths(cy, cm, -1);
    return mkPeriod(kind, `S${cy}-${pad(cm)}`, clampDay(py, pm, sd) + 1, close);
  }
  if (kind === 'calendar_quarter') {
    const q = Math.floor((m - 1) / 3);
    return mkPeriod(kind, `${y}-Q${q + 1}`, clampDay(y, q * 3 + 1, 1), clampDay(y, q * 3 + 3, 31));
  }
  if (kind === 'calendar_year') return mkPeriod(kind, String(y), clampDay(y, 1, 1), clampDay(y, 12, 31));
  if (kind === 'card_year') {
    const a = anchor !== null && anchor !== undefined ? anchor : clampDay(y, 1, 1);
    const [, am, ad] = parts(a);
    let yr = y, start = clampDay(yr, am, ad);
    if (d < start) { yr -= 1; start = clampDay(yr, am, ad); }
    return mkPeriod(kind, `Y${iso(start)}`, start, clampDay(yr + 1, am, ad) - 1);
  }
  throw new Error(`Unknown period kind: ${kind}`);
}
function previousPeriod(p, sd, anchor) { return periodFor(p.kind, p.start - 1, sd, anchor); }

// ---------------------------------------------------------------- reference data
const MCC = new Map(DATA.mcc.map(([c, desc, range]) => [c, { description: desc, range }]));
function mccDescription(mcc) {
  if (!mcc) return 'Unknown';
  const info = MCC.get(mcc);
  if (info) return info.description;
  const n = parseInt(mcc, 10);
  if (n >= 3000 && n <= 3350) return 'Airline';
  if (n >= 3351 && n <= 3500) return 'Car rental';
  if (n >= 3501 && n <= 3999) return 'Hotel / lodging';
  return 'Unlisted MCC';
}
function normaliseMcc(v) {
  const s = String(v ?? '').trim();
  if (!s) return '';
  if (!/^\d{1,4}$/.test(s)) throw new Error(`MCC must be up to 4 digits, got ${v}`);
  return s.padStart(4, '0');
}
function codeSet(items) {
  const ranges = (items || []).map(String).map(it => {
    if (it.includes('-')) { const [a, b] = it.split('-'); return [parseInt(a, 10), parseInt(b, 10)]; }
    const n = parseInt(it, 10); return [n, n];
  });
  return { items: (items || []).map(String), ranges,
    has(mcc) { if (!mcc) return false; const n = parseInt(String(mcc), 10); return ranges.some(([a, b]) => a <= n && n <= b); },
    get size() { return ranges.length; } };
}
function expand(items, sets) {
  const out = [];
  for (const item of items || []) {
    const s = String(item).trim();
    if (s.startsWith('@')) {
      const name = s.slice(1);
      if (!(name in sets)) throw new Error(`Unknown exclusion set @${name}`);
      out.push(...expand(sets[name], sets));
    } else out.push(s);
  }
  return out;
}
function parseClause(raw, sets) {
  const c = {
    mccs: 'mccs' in raw ? codeSet(expand(raw.mccs, sets)) : null,
    exclude_mccs: 'exclude_mccs' in raw ? codeSet(expand(raw.exclude_mccs, sets)) : null,
    channels: 'channels' in raw ? new Set(raw.channels) : null,
    foreign_currency: raw.foreign_currency === undefined ? null : raw.foreign_currency,
    exclude_merchants: (raw.exclude_merchants || []).map(m => String(m).toLowerCase()),
  };
  c.matches = p => {
    if (c.mccs !== null && !c.mccs.has(p.mcc)) return false;
    if (c.exclude_mccs !== null && c.exclude_mccs.has(p.mcc)) return false;
    if (c.channels !== null && !c.channels.has(p.channel)) return false;
    if (c.foreign_currency !== null && !!p.foreign_currency !== c.foreign_currency) return false;
    const name = (p.merchant || '').toLowerCase();
    return !c.exclude_merchants.some(m => name.includes(m));
  };
  return c;
}
function parseCap(raw, defGroup) {
  if (!raw) return null;
  const cap = { amount: Number(raw.amount), period: raw.period || 'calendar_month', unit: raw.unit || 'spend', group: raw.group || defGroup };
  if (!PERIODS.includes(cap.period)) throw new Error(`Unknown period ${cap.period}`);
  return cap;
}
function parseMin(raw) {
  if (!raw) return null;
  const spec = { amount: Number(raw.amount), period: raw.period || 'calendar_month', scope: raw.scope || 'rule' };
  if (!PERIODS.includes(spec.period)) throw new Error(`Unknown period ${spec.period}`);
  return spec;
}
function parseCard(id, raw, sets) {
  const base = raw.base || {};
  const bonuses = (raw.bonuses || []).map(b => {
    if (!b.id) throw new Error('every bonus needs an id');
    const clausesRaw = (b.match || {}).any || [{}];
    const rule = { id: b.id, label: b.label || b.id, rate: Number(b.rate),
      clauses: clausesRaw.map(c => parseClause(c, sets)), cap: parseCap(b.cap, b.id),
      min_spend: parseMin(b.min_spend), requires_selection: b.requires_selection || null };
    if (!isFinite(rule.rate)) throw new Error(`bonus ${b.id} needs a numeric rate`);
    rule.group = rule.cap && rule.cap.group ? rule.cap.group : rule.id;
    rule.matches = p => rule.clauses.some(c => c.matches(p));
    return rule;
  });
  const basis = raw.window_basis || 'posting_date';
  if (!['posting_date', 'transaction_date'].includes(basis)) throw new Error(`${id}: window_basis must be posting_date or transaction_date`);
  const cardType = raw.card_type || 'credit';
  if (!['credit', 'debit'].includes(cardType)) throw new Error(`${id}: card_type must be credit or debit`);
  const mfRaw = raw.monthly_fee;
  const monthlyFee = mfRaw ? { amount: Number(mfRaw.amount), waive_txns: parseInt(mfRaw.waive_txns || 0, 10),
    waive_spend: Number(mfRaw.waive_spend || 0), free_months: parseInt(mfRaw.free_months || 0, 10) } : null;
  if (monthlyFee && !isFinite(monthlyFee.amount)) throw new Error(`${id}: monthly_fee needs a numeric amount`);
  const t = {
    id, name: raw.name || id, issuer: raw.issuer || '', bank: raw.bank || 'default', network: raw.network || '',
    reward_type: raw.reward_type || 'miles',
    annual_fee: raw.annual_fee === null || raw.annual_fee === undefined ? null : Number(raw.annual_fee),
    first_year_free: !!raw.first_year_free, fcy_fee_pct: Number(raw.fcy_fee_pct ?? 3.25),
    window_basis: basis, window_grace_days: parseInt(raw.window_grace_days || 0, 10),
    base_rate: Number(base.rate ?? 0), base_block: Number(base.block ?? 1),
    fcy_base_rate: raw.fcy_base_rate === null || raw.fcy_base_rate === undefined ? null : Number(raw.fcy_base_rate),
    bonuses, exclusions: codeSet(expand(raw.exclusions || [], sets)), min_spend: parseMin(raw.min_spend),
    selectable_categories: [...(raw.selectable_categories || [])], max_selections: parseInt(raw.max_selections || 0, 10),
    notes: String(raw.notes || '').trim(), sources: [...(raw.sources || [])],
    last_verified: dn(raw.last_verified), confidence: raw.confidence || 'low', raw, overridden: false,
    card_type: cardType, monthly_fee: monthlyFee,
  };
  t.unit = { miles: 'miles', cashback: '$', points: 'pts' }[t.reward_type] || '';
  t.rateLabel = r => t.reward_type === 'cashback' ? `${(r * 100).toFixed(2)}%`.replace('.00%', '%') : `${r} ${t.reward_type === 'miles' ? 'mpd' : 'pts/$'}`;
  t.isExcluded = mcc => !!mcc && t.exclusions.has(mcc);
  // every matching rule, top spend tier first; the first whose minimum is met applies
  t.candidates = (p, selections) => {
    if (t.isExcluded(p.mcc)) return [];
    const chosen = new Set(selections || []);
    return bonuses.filter(rule => !(rule.requires_selection && !chosen.has(rule.requires_selection)) && rule.matches(p));
  };
  t.classify = (p, selections) => {
    if (t.isExcluded(p.mcc)) return ['excluded', null];
    const c = t.candidates(p, selections);
    return c.length ? ['bonus', c[0]] : ['base', null];
  };
  t.baseRateFor = p => (p.foreign_currency && t.fcy_base_rate !== null ? t.fcy_base_rate : t.base_rate);
  t.earn = (amount, rate) => {
    const sign = amount < 0 ? -1 : 1, amt = Math.abs(amount);
    if (t.reward_type === 'cashback' && t.base_block <= 1) return sign * pyRound(amt * rate, 2);
    const block = t.base_block || 1;
    const blocks = Math.trunc(floorDiv(amt, block) + 1e-9);
    return sign * blocks * block * rate;
  };
  return t;
}
function loadCatalog(overrides) {
  const doc = JSON.parse(JSON.stringify(DATA.catalog));
  const sets = doc.exclusion_sets || {};
  const raw = doc.cards || {};
  const over = new Set();
  for (const [cid, card] of Object.entries(overrides || {})) if (card) { raw[cid] = card; over.add(cid); }
  const out = {};
  for (const [cid, r] of Object.entries(raw)) {
    try { out[cid] = parseCard(cid, r, sets); out[cid].overridden = over.has(cid); }
    catch (e) {
      if (!over.has(cid)) throw e;
      // a broken custom definition falls back to the built-in one (or is skipped)
      const builtin = DATA.catalog.cards[cid];
      if (builtin) { out[cid] = parseCard(cid, JSON.parse(JSON.stringify(builtin)), sets); out[cid].broken = String(e.message || e); }
    }
  }
  return out;
}
function validateCard(id, raw) {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) throw new Error('The card definition must be an object.');
  return parseCard(id, raw, DATA.catalog.exclusion_sets || {});
}
function bankProfile(bank) {
  const merged = JSON.parse(JSON.stringify(DATA.banks.default));
  Object.assign(merged, DATA.banks[bank] || {});
  return merged;
}
const CATS = DATA.categories.categories.map(c => [c.name, codeSet(c.mccs)]);
function categoryForMcc(mcc) { for (const [name, codes] of CATS) if (codes.has(mcc)) return name; return DATA.categories.default || 'Other'; }
function categoryNames() { return [...CATS.map(c => c[0]), DATA.categories.default || 'Other']; }

// ---------------------------------------------------------------- posting
const MIN_SAMPLES = 5;
const HOL = {};
function holidaySet(country) { return HOL[country] || (HOL[country] = new Set((DATA.holidays[country] || []).map(dn))); }
function isBusinessDay(d, country = 'SG', sat = false) {
  const w = dow(d);
  if (w === 0 || (w === 6 && !sat)) return false;
  return !holidaySet(country).has(d);
}
function addBusinessDays(d, n, country = 'SG', sat = false) {
  let cur = d;
  if (n <= 0) { while (!isBusinessDay(cur, country, sat)) cur += 1; return cur; }
  let added = 0;
  while (added < n) { cur += 1; if (isBusinessDay(cur, country, sat)) added += 1; }
  return cur;
}
function businessDaysBetween(start, end, country = 'SG', sat = false) {
  if (end <= start) return 0;
  let count = 0, cur = start;
  while (cur < end) { cur += 1; if (isBusinessDay(cur, country, sat)) count += 1; }
  return count;
}
function channelGroup(channel, foreign) {
  if (foreign) return 'foreign';
  if (['online', 'online_mobile_wallet', 'recurring'].includes(channel)) return 'online';
  return 'local';
}
function percentile(v, pct) { const s = [...v].sort((a, b) => a - b); return s[Math.max(0, Math.ceil(pct * s.length) - 1)]; }
class PostingEstimator {
  constructor(wallet, txns, bankOfCard, country = 'SG') {
    this.country = country; this.bankOfCard = bankOfCard; this.byCard = new Map(); this.byBank = new Map();
    for (const t of txns) {
      if (t.status !== 'posted' || t._pd === null || !t.card_id || t.amount <= 0) continue;
      const bank = bankOfCard[t.card_id] || 'default';
      const sat = !!bankProfile(bank).posts_on_saturday;
      const lag = businessDaysBetween(t._d, t._pd, country, sat);
      if (lag > 30) continue;
      const grp = channelGroup(t.channel, t.foreign_currency);
      push(this.byCard, `${t.card_id}|${grp}`, lag); push(this.byBank, `${bank}|${grp}`, lag);
    }
  }
  lag(cardId, channel, foreign) {
    const grp = channelGroup(channel, foreign), bank = this.bankOfCard[cardId] || 'default';
    for (const [key, store, label] of [[`${cardId}|${grp}`, this.byCard, 'your history (this card)'], [`${bank}|${grp}`, this.byBank, 'your history (this bank)']]) {
      const s = store.get(key) || [];
      if (s.length >= MIN_SAMPLES) {
        const p50 = pyRound(median(s));
        return { p50, p90: Math.max(p50, percentile(s, 0.9)), source: label, samples: s.length };
      }
    }
    const prof = bankProfile(bank)[grp];
    return { p50: parseInt(prof.p50, 10), p90: parseInt(prof.p90, 10), source: 'bank estimate', samples: 0 };
  }
  estimate(cardId, d, channel, foreign) {
    const sat = !!bankProfile(this.bankOfCard[cardId] || 'default').posts_on_saturday;
    const lag = this.lag(cardId, channel, foreign);
    const typical = addBusinessDays(d, lag.p50, this.country, sat);
    return { txn_date: d, typical, late: addBusinessDays(d, lag.p90, this.country, sat), lag, actual: null, best: typical };
  }
  forTxn(t) {
    if (t.status === 'posted' && t._pd !== null)
      return { txn_date: t._d, typical: t._pd, late: t._pd, lag: { p50: 0, p90: 0, source: 'actual', samples: 0 }, actual: t._pd, best: t._pd };
    return this.estimate(t.card_id, t._d, t.channel, t.foreign_currency);
  }
}
function push(map, key, v) { if (!map.has(key)) map.set(key, []); map.get(key).push(v); }

// ---------------------------------------------------------------- records
const CHANNELS = {
  in_person: 'In person (insert / swipe card)', contactless_card: 'Contactless - physical card tap',
  mobile_contactless: 'Contactless - Apple/Google/Samsung Pay tap', online: 'Online (card details entered)',
  online_mobile_wallet: 'Online / in-app via Apple/Google Pay', recurring: 'Recurring / auto-billing',
};
const DEFAULT_SETTINGS = {
  home_currency: 'SGD', country: 'SG', users: ['Me', 'Spouse'], monthly_budget: 4000,
  category_budgets: { Dining: 600, Groceries: 700, Transport: 300, Shopping: 500, 'Bills & Utilities': 400 },
  month_overrides: {}, mile_value: 0.015, point_value: 0.005, af_alert_days: 30, payment_alert_days: 5, stale_terms_days: 90,
};
const numOrNull = v => (v === null || v === undefined || v === '' ? null : Number(v));
function normTxn(r) {
  const t = Object.assign({ mcc: '', category: '', channel: 'in_person', foreign_currency: false, original_currency: '',
    original_amount: null, spent_by: '', status: 'pending', posted_date: null, mcc_confirmed: false,
    exclude_from_budget: false, notes: '', created_at: '', card_id: '', merchant: '' }, r);
  t.amount = Number(t.amount) || 0; t.mcc = t.mcc ? String(t.mcc) : '';
  t._d = dn(t.txn_date); t._pd = dn(t.posted_date);
  return t;
}
function normCard(r) {
  const c = Object.assign({ holder: '', last4: '', statement_day: 1, payment_due_days: null, annual_fee_date: null,
    annual_fee_amount: null, approved_date: null, credit_limit: null, selected_categories: [], custom_min_spend: null,
    custom_max_spend: null, custom_period: 'statement_month', welcome_min_spend: null, welcome_deadline: null,
    welcome_reward: '', active: true, notes: '' }, r);
  for (const k of ['annual_fee_amount', 'credit_limit', 'custom_min_spend', 'custom_max_spend', 'welcome_min_spend']) c[k] = numOrNull(c[k]);
  c.statement_day = parseInt(c.statement_day || 1, 10);
  c.payment_due_days = c.payment_due_days ? parseInt(c.payment_due_days, 10) : null;
  c._af = dn(c.annual_fee_date); c._approved = dn(c.approved_date); c._wd = dn(c.welcome_deadline);
  return c;
}
function normFee(r) { const e = Object.assign({ amount: null, resolved_on: null, channel: '', notes: '' }, r); e._fd = dn(e.fee_date); e._ro = dn(e.resolved_on); return e; }

// ---------------------------------------------------------------- ledger
function rewardValue(terms, reward, settings) {
  if (terms.reward_type === 'cashback') return reward;
  if (terms.reward_type === 'points') return reward * Number(settings.point_value ?? 0.005);
  return reward * Number(settings.mile_value ?? 0.015);
}
function minStatus(label, period, required, current, after) {
  const s = { label, period, required, current, after };
  s.met = current >= required - EPS;
  s.shortfall = Math.max(required - current, 0);
  s.shortfall_after = Math.max(required - (after !== null ? after : current), 0);
  return s;
}
class CardLedger {
  constructor(card, terms, estimator, today, settings) {
    Object.assign(this, { card, terms, estimator, today, settings: settings || {} });
    this.selections = new Set(card.selected_categories || []);
    this.results = []; this.capUsed = new Map(); this.minTotals = new Map(); this.spend = new Map(); this.pending = new Map();
    this.cardMinSpecs = []; const seen = new Set(), amounts = new Map();
    for (const spec of [terms.min_spend, ...terms.bonuses.filter(r => r.min_spend).map(r => r.min_spend)]) {
      if (spec && (spec === terms.min_spend || spec.scope === 'card')) {
        if (!amounts.has(spec.period)) amounts.set(spec.period, new Set());
        amounts.get(spec.period).add(spec.amount);
        if (!seen.has(spec.period)) { seen.add(spec.period); this.cardMinSpecs.push(spec); }
      }
    }
    // periods with more than one card-wide minimum = spend tiers (e.g. S$800 / S$1,600)
    this.tieredPeriods = new Set([...amounts].filter(([, v]) => v.size > 1).map(([k]) => k));
  }
  period(kind, d) { return periodFor(kind, d, this.card.statement_day, this.card._approved); }
  basis(d, posting) {
    if (this.terms.window_basis === 'transaction_date') {
      let basis = d, late = d;
      const grace = this.terms.window_grace_days;
      if (grace) {
        const cutoff = this.period('calendar_month', d).end + grace;
        if (posting.best > cutoff) basis = posting.best;
        if (posting.late > cutoff) late = posting.late;
      }
      return [basis, late];
    }
    return [posting.best, posting.actual !== null ? posting.actual : posting.late];
  }
  windowKinds() {
    const k = [];
    for (const r of this.terms.bonuses) { if (r.cap) k.push(r.cap.period); if (r.min_spend) k.push(r.min_spend.period); }
    if (this.terms.min_spend) k.push(this.terms.min_spend.period);
    return k.length ? k : ['statement_month'];
  }
  primaryWindowKind() { return this.windowKinds()[0]; }
  spendKinds() { return [...new Set(['statement_month', 'calendar_month', this.card.custom_period || 'statement_month'])]; }
  minKeys(status, rules, basis) {
    if (status === 'excluded') return [];
    const keys = this.cardMinSpecs.map(s => `card|${s.period}|${this.period(s.period, basis).key}`);
    for (const rule of rules) if (rule.min_spend && ['rule', 'group'].includes(rule.min_spend.scope)) {
      const key = `${rule.group}|${rule.min_spend.period}|${this.period(rule.min_spend.period, basis).key}`;
      if (!keys.includes(key)) keys.push(key);
    }
    return keys;
  }
  specsFor(rule) {
    const s = [];
    if (this.terms.min_spend) s.push(['card', this.terms.min_spend]);
    if (rule.min_spend) s.push([rule.min_spend.scope === 'card' ? 'card' : rule.group, rule.min_spend]);
    return s;
  }
  minStatuses(rule, basis, extra = 0) {
    return this.specsFor(rule).map(([scope, spec]) => {
      const p = this.period(spec.period, basis);
      const cur = this.minTotals.get(`${scope}|${spec.period}|${p.key}`) || 0;
      const label = scope !== 'card' ? `Minimum for ${rule.label}`
        : this.tieredPeriods.has(spec.period) ? `Card minimum spend (${money(spec.amount, 0)} tier)` : 'Card minimum spend';
      return minStatus(label, p, spec.amount, cur, extra ? cur + extra : null);
    });
  }
  minMet(rule, basis) { return this.minStatuses(rule, basis).every(m => m.met); }
  periodOpen(rule, basis) {
    const kinds = [...this.specsFor(rule).map(([, s]) => s.period), ...(rule.cap ? [rule.cap.period] : [])];
    return kinds.some(k => this.period(k, basis).end >= this.today);
  }
  add(map, key, v) { map.set(key, (map.get(key) || 0) + v); }
  run(txns) {
    const mine = txns.filter(t => t.card_id === this.card.id && !t.deleted);
    const results = [];
    for (const t of mine) {
      const posting = this.estimator.forTxn(t);
      const [basis, late] = this.basis(t._d, posting);
      const [status, rule] = this.terms.classify(t, this.selections);
      const r = { txn: t, posting, basis, basis_late: late, status, rule, bonus_spend: 0, base_spend: 0, reward: 0, provisional: false, window_risk: false, note: '',
        candidates: this.terms.candidates(t, this.selections) };
      for (const k of new Set(this.windowKinds())) if (this.period(k, basis).key !== this.period(k, late).key) r.window_risk = true;
      for (const key of this.minKeys(status, r.candidates, basis)) this.add(this.minTotals, key, t.amount);
      for (const kind of this.spendKinds()) {
        const pk = `${kind}|${this.period(kind, basis).key}`;
        this.add(this.spend, pk, t.amount);
        if (t.status !== 'posted') this.add(this.pending, pk, t.amount);
      }
      results.push(r);
    }
    results.sort((a, b) => a.basis - b.basis || a.txn._d - b.txn._d || (a.txn.created_at < b.txn.created_at ? -1 : a.txn.created_at > b.txn.created_at ? 1 : 0));
    for (const r of results) this.applyReward(r);
    this.results = results;
    return results;
  }
  applyReward(r) {
    const t = r.txn, terms = this.terms, baseRate = terms.baseRateFor(t);
    if (r.status === 'excluded') { r.note = 'MCC excluded from rewards'; return; }
    if (r.status === 'base' || !r.rule) { r.base_spend = t.amount; r.reward = terms.earn(t.amount, baseRate); return; }
    const cands = r.candidates.length ? r.candidates : [r.rule];
    const rule = cands.find(c => this.minMet(c, r.basis)) || null;
    if (!rule) { // no tier qualifies; report the lowest (the nearest to reach)
      r.rule = cands[cands.length - 1];
      r.status = 'bonus_min_unmet'; r.base_spend = t.amount; r.reward = terms.earn(t.amount, baseRate);
      r.provisional = this.periodOpen(r.rule, r.basis); r.note = 'Minimum spend not met for this window'; return;
    }
    r.rule = rule;
    r.provisional = this.periodOpen(rule, r.basis);
    const [bs, reward] = this.capped(rule, t.amount, baseRate, r.basis, true);
    r.bonus_spend = bs; r.base_spend = t.amount - bs; r.reward = reward;
    if (bs + EPS < t.amount) r.note = 'Bonus cap reached - part earned base rate';
  }
  capped(rule, amount, baseRate, basis, commit) {
    const terms = this.terms, cap = rule.cap;
    if (!cap) return [amount, terms.earn(amount, rule.rate)];
    const key = `${cap.group}|${this.period(cap.period, basis).key}`;
    const used = this.capUsed.get(key) || 0;
    let bonusSpend, newUsed, reward;
    if (cap.unit === 'reward') {
      const full = terms.earn(amount, rule.rate);
      let granted;
      if (amount < 0) { granted = full; newUsed = Math.max(used + full, 0); bonusSpend = amount; }
      else { granted = Math.max(Math.min(full, cap.amount - used), 0); newUsed = used + granted; bonusSpend = full > 0 ? amount * (granted / full) : 0; }
      reward = granted + terms.earn(amount - bonusSpend, baseRate);
    } else {
      if (amount < 0) { bonusSpend = amount; newUsed = Math.max(used + amount, 0); }
      else { bonusSpend = Math.max(Math.min(amount, cap.amount - used), 0); newUsed = used + amount; }
      reward = terms.earn(bonusSpend, rule.rate) + terms.earn(amount - bonusSpend, baseRate);
    }
    if (commit) this.capUsed.set(key, newUsed);
    return [bonusSpend, reward];
  }
  capStatus(rule, d) {
    if (!rule.cap) return null;
    const p = this.period(rule.cap.period, d);
    return [p, this.capUsed.get(`${rule.cap.group}|${p.key}`) || 0, rule.cap.amount];
  }
  usage(period) {
    const rs = this.results.filter(r => r.status !== 'excluded' && period.contains(r.basis));
    return [rs.filter(r => r.txn.amount > 0).length, rs.reduce((s, r) => s + r.txn.amount, 0)];
  }
  totalReward(start, end) {
    return this.results.filter(r => (start == null || r.basis >= start) && (end == null || r.basis <= end)).reduce((s, r) => s + r.reward, 0);
  }
  evaluate(p, d) {
    const terms = this.terms, card = this.card;
    const posting = this.estimator.estimate(card.id, d, p.channel, p.foreign_currency);
    const [basis, late] = this.basis(d, posting);
    let [status, rule] = terms.classify(p, this.selections);
    const kind = rule && rule.cap ? rule.cap.period : this.primaryWindowKind();
    const win = this.period(kind, basis), winLate = this.period(kind, late);
    const baseRate = terms.baseRateFor(p);
    const warnings = [], good = [], info = [];
    let mins = [], capLimit = null, capHeadroom = null, rateApplied = baseRate, bonusSpend = 0, reward, potential;
    if (status === 'excluded') { reward = potential = 0; warnings.push(`MCC ${p.mcc} is excluded from rewards on this card.`); }
    else if (status === 'base' || !rule) { reward = potential = terms.earn(p.amount, baseRate); }
    else {
      const cands = terms.candidates(p, this.selections);
      let chosen = null;
      for (const cand of cands) {
        const ms = this.minStatuses(cand, basis, p.amount);
        if (ms.every(m => (m.after === null ? m.current : m.after) >= m.required - EPS)) { chosen = cand; mins = ms; break; }
      }
      rule = chosen || cands[cands.length - 1];
      if (!chosen) mins = this.minStatuses(rule, basis, p.amount);
      if (rule.cap) { const [, used, limit] = this.capStatus(rule, basis); capLimit = limit; capHeadroom = Math.max(limit - used, 0); }
      let bonusReward;
      [bonusSpend, bonusReward] = this.capped(rule, p.amount, baseRate, basis, false);
      if (chosen) {
        status = 'bonus'; reward = potential = bonusReward; rateApplied = rule.rate;
        good.push(`Earns ${terms.rateLabel(rule.rate)}: ${rule.label}.`);
        const top = cands[0];
        if (top !== rule) { // a lower spend tier applies; say what the next one needs
          potential = this.capped(top, p.amount, baseRate, basis, false)[1];
          const short = this.minStatuses(top, basis, p.amount).find(m => m.shortfall_after > EPS);
          if (short && top.rate > rule.rate + EPS)
            info.push(`${money(short.shortfall_after)} more card spend by ${fmt(short.period.end, '%d %b')} lifts this to ${terms.rateLabel(top.rate)} (${top.label}).`);
        }
      } else {
        status = 'bonus_min_unmet'; reward = terms.earn(p.amount, baseRate); potential = bonusReward;
        for (const m of mins) if (m.shortfall_after > EPS)
          warnings.push(`${m.label}: ${money(m.shortfall_after)} more needed by ${fmt(m.period.end, '%d %b')} for the bonus to apply.`);
      }
      for (const m of mins) if (!m.met && m.shortfall_after <= EPS) good.push(`This purchase completes the ${m.label.toLowerCase()} (${m.period.label}).`);
      if (capHeadroom !== null) {
        if (capHeadroom <= EPS) warnings.push(`Bonus cap (${money(capLimit, 0)}) already used up for ${win.label}.`);
        else if (capHeadroom + EPS < p.amount) warnings.push(`Only ${money(capHeadroom)} of bonus cap left for ${win.label}; the rest earns the base rate.`);
      }
    }
    const current = this.period(kind, d);
    if (win.key !== current.key)
      info.push(`Expected to post ${fmt(posting.typical, '%a %d %b')}, so it counts towards the next window (${win.label}), not the current one (${current.label}).`);
    if (win.key !== winLate.key) {
      if (terms.window_basis === 'posting_date') {
        const safe = this.lastSafeDay(win, p);
        const advice = safe !== null ? `Buy by ${fmt(safe, '%a %d %b')} to be sure it counts in this window.`
          : `No purchase date left in this window is safe; if the bonus matters, wait until ${fmt(winLate.start, '%d %b')} (new window).`;
        warnings.push(`May post as late as ${fmt(posting.late, '%a %d %b')} and fall into the next window (${winLate.label}). ${advice}`);
      } else warnings.push(`Late posting could move this into ${winLate.label}.`);
    }
    const cmin = card.custom_min_spend, cmax = card.custom_max_spend;
    if (cmin || cmax) {
      const ck = card.custom_period || 'statement_month', cp = this.period(ck, basis);
      const spent = this.spend.get(`${ck}|${cp.key}`) || 0;
      if (cmax && spent + p.amount > cmax + EPS) warnings.push(`Goes over your own ${money(cmax, 0)} limit for this card (${cp.label}).`);
      if (cmin && spent < cmin && cmin <= spent + p.amount) good.push(`Reaches your ${money(cmin, 0)} target for this card (${cp.label}).`);
    }
    if (card.credit_limit) {
      const sp = this.period('statement_month', basis);
      if ((this.spend.get(`statement_month|${sp.key}`) || 0) + p.amount > 0.9 * card.credit_limit) warnings.push('Would use over 90% of the credit limit this cycle.');
    }
    const fx = p.foreign_currency ? pyRound(p.amount * terms.fcy_fee_pct / 100, 2) : 0;
    if (fx) warnings.push(`Foreign-currency fee about ${money(fx)} (${pyFloat(terms.fcy_fee_pct)}%).`);
    const value = rewardValue(terms, reward, this.settings), potentialValue = rewardValue(terms, potential, this.settings);
    const bonusPart = status === 'bonus' ? bonusSpend : 0;
    return { card, terms, status, rule, posting, basis, window: win, window_late: winLate, rate_applied: rateApplied,
      bonus_spend: bonusPart, base_spend: p.amount - bonusPart, reward, potential_reward: potential, value,
      potential_value: potentialValue, fx_fee: fx, net_value: value - fx, cap_limit: capLimit, cap_headroom: capHeadroom,
      mins, warnings, good, info };
  }
  commit(p, d) {
    const ev = this.evaluate(p, d), basis = ev.basis;
    const [status] = this.terms.classify(p, this.selections);
    for (const key of this.minKeys(status, this.terms.candidates(p, this.selections), basis)) this.add(this.minTotals, key, p.amount);
    for (const kind of this.spendKinds()) this.add(this.spend, `${kind}|${this.period(kind, basis).key}`, p.amount);
    if (ev.status === 'bonus' && ev.rule) this.capped(ev.rule, p.amount, this.terms.baseRateFor(p), basis, true);
    return ev;
  }
  lastSafeDay(win, p) {
    for (let d = win.end; d >= Math.max(this.today, win.start); d--)
      if (this.estimator.estimate(this.card.id, d, p.channel, p.foreign_currency).late <= win.end) return d;
    return null;
  }
}

// ---------------------------------------------------------------- engine
class Engine {
  constructor({ wallet = [], transactions = [], settings = {}, overrides = {}, today = null, catalog = null }) {
    this.settings = Object.assign({}, DEFAULT_SETTINGS, settings);
    this.catalog = catalog || loadCatalog(overrides);
    this.wallet = wallet.filter(c => !c.deleted).map(normCard);
    this.transactions = transactions.filter(t => !t.deleted).map(normTxn);
    this.today = today !== null ? dn(today) : todayLocal();
    this.cardById = Object.fromEntries(this.wallet.map(c => [c.id, c]));
    const bankOf = Object.fromEntries(this.wallet.map(c => [c.id, this.termsFor(c).bank]));
    this.estimator = new PostingEstimator(this.wallet, this.transactions, bankOf, this.settings.country || 'SG');
    this.ledgers = {};
    for (const c of this.wallet) {
      const led = new CardLedger(c, this.termsFor(c), this.estimator, this.today, this.settings);
      led.run(this.transactions); this.ledgers[c.id] = led;
    }
    this.resultByTxn = {};
    for (const led of Object.values(this.ledgers)) for (const r of led.results) this.resultByTxn[r.txn.id] = r;
  }
  termsFor(card) { return this.catalog[card.catalog_id] || this.catalog.generic; }
  activeCards() { return this.wallet.filter(c => c.active); }
  cardLabel(id) {
    const c = this.cardById[id];
    if (!c) return 'Cash / other';
    return `${c.nickname}${c.last4 ? ` ...${c.last4}` : ''}${c.holder ? ` (${c.holder})` : ''}`;
  }
  category(t) { return t.category || categoryForMcc(t.mcc); }
  advise(purchase, d, holder) {
    const p = Object.assign({ merchant: '', mcc: '', channel: 'in_person', foreign_currency: false }, purchase);
    const day = dn(d);
    const cards = this.activeCards().filter(c => [null, undefined, '', 'Anyone'].includes(holder) || ['', holder].includes(c.holder));
    const evals = cards.map(c => this.ledgers[c.id].evaluate(p, day));
    const key = e => [e.status !== 'excluded' ? 1 : 0, pyRound(e.net_value, 4), e.mins.some(m => !m.met && m.shortfall_after <= EPS) ? 1 : 0, e.potential_value];
    return evals.map((e, i) => [key(e), i, e]).sort((a, b) => { for (let k = 0; k < 4; k++) if (a[0][k] !== b[0][k]) return b[0][k] - a[0][k]; return a[1] - b[1]; }).map(x => x[2]);
  }
}

// ---------------------------------------------------------------- thresholds
function threshold(card_id, kind, label, period, used, limit, pending = 0, at_risk = 0, note = '', met = null) {
  const t = { card_id, kind, label, period, used, limit, pending, at_risk, note };
  t.remaining = limit - used;
  t.pct = limit <= 0 ? 0 : used / limit;
  if (met !== null) t.status = met ? 'met' : 'unmet';
  else if (kind === 'cap' || kind === 'custom_max') t.status = used >= limit - EPS ? (kind === 'cap' ? 'full' : 'over') : (t.pct >= 0.8 ? 'warn' : 'ok');
  else t.status = used >= limit - EPS ? 'met' : 'unmet';
  t.daysLeft = today => period.daysLeft(today);
  return t;
}
function pendingIn(eng, cardId, group, period, kind) {
  const led = eng.ledgers[cardId];
  let pending = 0, risk = 0;
  for (const r of led.results) {
    if (r.txn.status === 'posted' || !period.contains(r.basis)) continue;
    if (group !== null && (!r.rule || r.rule.group !== group)) continue;
    pending += r.txn.amount;
    if (led.period(kind, r.basis_late).key !== period.key) risk += r.txn.amount;
  }
  return [pending, risk];
}
function cardThresholds(eng, cardId, on = null) {
  const today = on !== null ? on : eng.today;
  const card = eng.cardById[cardId], led = eng.ledgers[cardId], terms = led.terms;
  const out = [], seen = new Set();
  for (const rule of terms.bonuses) {
    if (rule.requires_selection && !led.selections.has(rule.requires_selection)) continue;
    if (rule.cap && !seen.has(rule.cap.group)) {
      seen.add(rule.cap.group);
      let labels = terms.bonuses.filter(r => r.cap && r.cap.group === rule.cap.group).map(r => r.label);
      let eff = rule;
      const tiers = terms.bonuses.filter(r => r.cap && r.cap.group === rule.cap.group && !(r.requires_selection && !led.selections.has(r.requires_selection)));
      if (new Set(tiers.map(r => r.min_spend ? r.min_spend.amount : 0)).size > 1) {
        // spend tiers share one cap group: show the tier in effect (or the first to reach)
        eff = tiers.find(r => led.minMet(r, today)) || tiers[tiers.length - 1];
        labels = [eff.label];
      }
      const [period, used, limit] = led.capStatus(eff, today);
      const [pending, risk] = pendingIn(eng, cardId, eff.group, period, eff.cap.period);
      const spendCap = eff.cap.unit === 'spend';
      const unit = spendCap ? 'bonus spend' : 'bonus cashback';
      out.push(threshold(cardId, 'cap', `Cap (${unit}): ${labels.join(' / ')}`, period, used, limit, spendCap ? pending : 0, spendCap ? risk : 0));
    }
    for (const m of (rule.min_spend || terms.min_spend) ? led.minStatuses(rule, today) : []) {
      const key = `\u0001${m.label}\u0001${m.period.key}`;
      if (seen.has(key)) continue;
      seen.add(key);
      const group = m.label.startsWith('Card') ? null : rule.group;
      const [pending, risk] = pendingIn(eng, cardId, group, m.period, m.period.kind);
      out.push(threshold(cardId, 'min', m.label, m.period, m.current, m.required, pending, risk));
    }
  }
  const ck = card.custom_period || 'statement_month', cp = led.period(ck, today);
  const spent = led.spend.get(`${ck}|${cp.key}`) || 0, pend = led.pending.get(`${ck}|${cp.key}`) || 0;
  if (card.custom_min_spend) out.push(threshold(cardId, 'custom_min', 'Your minimum target', cp, spent, card.custom_min_spend, pend));
  if (card.custom_max_spend) out.push(threshold(cardId, 'custom_max', 'Your spending limit', cp, spent, card.custom_max_spend, pend));
  const mf = terms.monthly_fee;
  if (mf && (mf.waive_txns || mf.waive_spend)) {
    const mp = led.period('calendar_month', today);
    if (!monthlyFeeFree(card, mf, mp.start)) {
      const [count, spend] = led.usage(mp);
      const conds = [...(mf.waive_txns ? [`${mf.waive_txns} transactions`] : []), ...(mf.waive_spend ? [`${money(mf.waive_spend, 0)} spend`] : [])];
      let note = mf.waive_txns ? `${count} of ${mf.waive_txns} transactions` : `${count} transactions`;
      if (mf.waive_spend) note += ` and ${money(spend, 0)} of ${money(mf.waive_spend, 0)} spend`;
      note += ` so far; either one waives the ${money(mf.amount)} fee for ${mp.label}.`;
      const [used, limit] = mf.waive_spend ? [spend, mf.waive_spend] : [count, mf.waive_txns];
      out.push(threshold(cardId, 'fee_waiver', 'Monthly fee waiver: ' + conds.join(' or '), mp, used, limit, 0, 0, note, monthlyFeeWaived(mf, count, spend)));
    }
  }
  if (card.welcome_min_spend && card._wd !== null && today <= card._wd) {
    const start = card._approved !== null ? card._approved : -1e9;
    const spend = led.results.filter(r => r.status !== 'excluded' && start <= r.txn._d && r.txn._d <= card._wd).reduce((s, r) => s + r.txn.amount, 0);
    const wp = mkPeriod('welcome', 'welcome', card._approved !== null ? card._approved : today, card._wd);
    out.push(threshold(cardId, 'welcome', `Welcome offer: ${card.welcome_reward || 'sign-up bonus'}`, wp, spend, card.welcome_min_spend, 0, 0,
      'Check the offer T&Cs: some count posting date and exclude certain MCCs.'));
  }
  return out;
}
function allThresholds(eng, on = null) { return eng.activeCards().flatMap(c => cardThresholds(eng, c.id, on)); }
function lastWindowSummary(eng, cardId) {
  const led = eng.ledgers[cardId], out = [];
  for (const th of cardThresholds(eng, cardId)) {
    if (!['cap', 'min'].includes(th.kind)) continue;
    const prev = previousPeriod(th.period, led.card.statement_day, led.card._approved);
    out.push(...cardThresholds(eng, cardId, prev.end).filter(t => t.label === th.label));
  }
  return out;
}

// ---------------------------------------------------------------- budget
function budgetLine(name, budget, spent, projected) {
  const l = { name, budget, spent, projected, remaining: budget - spent, pct: budget <= 0 ? 0 : spent / budget };
  l.status = budget <= 0 ? 'none' : spent > budget ? 'over' : projected > budget * 1.02 ? 'trending_over' : l.pct >= 0.8 ? 'warn' : 'ok';
  return l;
}
function monthBudget(eng, month = null) {
  const today = eng.today, [ty, tm, td] = parts(today);
  month = month || `${ty}-${pad(tm)}`;
  const [y, m] = month.split('-').map(Number), days = dim(y, m);
  const elapsed = y === ty && m === tm ? td : clampDay(y, m, 1) > today ? 0 : days;
  const s = eng.settings;
  const overall = Number((s.month_overrides || {})[month] ?? s.monthly_budget ?? 0) || 0;
  const catBudgets = Object.fromEntries(Object.entries(s.category_budgets || {}).map(([k, v]) => [k, Number(v || 0)]));
  const byCat = {}, byPerson = {}, byCard = {};
  for (const t of eng.transactions) {
    if (fmt(t._d, '%Y-%m') !== month || t.exclude_from_budget) continue;
    const cat = eng.category(t);
    byCat[cat] = (byCat[cat] || 0) + t.amount;
    const who = t.spent_by || 'Unassigned';
    byPerson[who] = (byPerson[who] || 0) + t.amount;
    const lbl = eng.cardLabel(t.card_id);
    byCard[lbl] = (byCard[lbl] || 0) + t.amount;
  }
  const project = sp => (elapsed <= 0 ? sp : elapsed < days ? sp / elapsed * days : sp);
  const total = Object.values(byCat).reduce((a, b) => a + b, 0);
  const names = [...new Set([...Object.keys(byCat), ...Object.keys(catBudgets)])]
    .sort((a, b) => (byCat[b] || 0) - (byCat[a] || 0) || a.localeCompare(b));
  const totalLine = budgetLine('Overall', overall, total, project(total));
  return { month, total: totalLine, categories: names.map(n => budgetLine(n, catBudgets[n] || 0, byCat[n] || 0, project(byCat[n] || 0))),
    by_person: byPerson, by_card: byCard, days_elapsed: elapsed, days_in_month: days,
    safe_daily_spend: days - elapsed > 0 ? Math.max(totalLine.remaining, 0) / (days - elapsed) : 0 };
}
function monthlyHistory(eng, months = 12) {
  const [y, m] = parts(eng.today), out = [];
  for (let i = months - 1; i >= 0; i--) {
    const idx = y * 12 + (m - 1) - i, key = `${Math.floor(idx / 12)}-${pad(idx % 12 + 1)}`;
    const mb = monthBudget(eng, key);
    out.push([key, mb.total.spent, mb.total.budget]);
  }
  return out;
}

// ---------------------------------------------------------------- fees
function titleCase(s) { return s.replace(/\w\S*/g, w => w[0].toUpperCase() + w.slice(1).toLowerCase()); }
function annualFeeStatus(eng, events, card) {
  const terms = eng.termsFor(card);
  const amount = card.annual_fee_amount !== null ? card.annual_fee_amount : terms.annual_fee;
  const tip = bankProfile(terms.bank).fee_waiver_tip || 'Call the card hotline or use in-app chat.';
  const history = events.filter(e => e.card_id === card.id).sort((a, b) => b._fd - a._fd);
  const lead = parseInt(eng.settings.af_alert_days ?? 30, 10);
  const d = card._af;
  const res = (status, message, days) => {
    const decided = history.filter(e => ['waived', 'paid', 'paid_for_bonus'].includes(e.outcome));
    return { card, fee_date: d, amount, days_until: days, status, message, tip, history,
      waiver_rate: decided.length ? decided.filter(e => e.outcome === 'waived').length / decided.length : null };
  };
  if (terms.card_type === 'debit' || amount === 0) {
    let msg = terms.card_type === 'debit' ? 'Debit card: no annual fee and no bill to pay.' : 'No annual fee.';
    if (terms.monthly_fee) msg += ` ${monthlyFeeText(terms.monthly_fee)}.`;
    return res('no_fee', msg, d === null ? null : d - eng.today);
  }
  if (d === null) return res('none', 'Add the next annual-fee date (card anniversary) to get reminders.', null);
  const resolved = history.find(e => e._fd === d && e.outcome !== 'pending');
  const days = d - eng.today;
  if (resolved) return res('resolved', `${titleCase(resolved.outcome.replace(/_/g, ' '))} on ${fmt(resolved._ro !== null ? resolved._ro : resolved._fd, '%d %b %Y')}.`, days);
  if (days > lead) return res('later', `Annual fee expected ${fmt(d, '%d %b %Y')} (${days} days).`, days);
  if (days > 0) return res('upcoming', `Annual fee bills in ${days} days (${fmt(d, '%d %b %Y')}). Plan your waiver request.`, days);
  if (days >= -45) return res('billed', `Annual fee should have billed on ${fmt(d, '%d %b %Y')}. Request the waiver now - banks usually only reverse it within ~30-60 days of billing.`, days);
  return res('billed', `Annual fee date ${fmt(d, '%d %b %Y')} passed ${-days} days ago - log the outcome.`, days);
}
function monthlyFeeText(mf) {
  const conds = [...(mf.waive_txns ? [`${mf.waive_txns} transactions`] : []), ...(mf.waive_spend ? [`${money(mf.waive_spend, 0)} spend`] : [])];
  let text = `Monthly fee ${money(mf.amount)}`;
  if (conds.length) text += ', waived in any calendar month with ' + conds.join(' or ');
  if (mf.free_months) text += ` (free for the first ${mf.free_months} months)`;
  return text;
}
function monthsBetween(a, b) { const [ay, am] = parts(a), [by, bm] = parts(b); return (by - ay) * 12 + bm - am; }
function monthlyFeeFree(card, mf, monthStart) { return !!(card._approved !== null && mf.free_months) && monthsBetween(card._approved, monthStart) < mf.free_months; }
function monthlyFeeWaived(mf, count, spend) {
  if (!(mf.waive_txns || mf.waive_spend)) return false;
  return !!(mf.waive_txns && count >= mf.waive_txns) || !!(mf.waive_spend && spend >= mf.waive_spend - 1e-9);
}
function monthlyFeeHistory(led, mf, start, today) {
  if (!led.results.length) return [0, 0];
  const bound = Math.max(start, Math.min(...led.results.map(r => r.basis)));
  const card = led.card;
  let p = previousPeriod(led.period('calendar_month', today), card.statement_day, card._approved);
  let checked = 0, charged = 0;
  while (p.start >= bound) {
    if (!monthlyFeeFree(card, mf, p.start)) { checked += 1; const [c, s] = led.usage(p); if (!monthlyFeeWaived(mf, c, s)) charged += 1; }
    p = previousPeriod(p, card.statement_day, card._approved);
  }
  return [checked, charged];
}
function paymentDues(eng) {
  const alert = parseInt(eng.settings.payment_alert_days ?? 5, 10), out = [];
  for (const card of eng.activeCards()) {
    const terms = eng.termsFor(card);
    if (terms.card_type === 'debit') continue; // paid straight from the bank account
    const days = card.payment_due_days || parseInt(bankProfile(terms.bank).payment_due_days ?? 25, 10);
    const current = periodFor('statement_month', eng.today, card.statement_day);
    const lastClose = current.start - 1;
    let due = lastClose + days, stmt = lastClose;
    if (due < eng.today) { stmt = current.end; due = current.end + days; }
    const led = eng.ledgers[card.id], sp = led.period('statement_month', stmt);
    const until = due - eng.today;
    out.push({ card, statement_date: stmt, due_date: due, days_until: until, statement_spend: led.spend.get(`statement_month|${sp.key}`) || 0, status: until <= alert ? 'soon' : 'ok' });
  }
  return out.sort((a, b) => a.due_date - b.due_date);
}

// ---------------------------------------------------------------- review
function purchaseOf(t) { return { amount: t.amount, merchant: t.merchant, mcc: t.mcc, channel: t.channel, foreign_currency: t.foreign_currency }; }
function freshLedgers(eng, cards, keep) {
  const out = {};
  for (const c of cards) { const led = new CardLedger(c, eng.termsFor(c), eng.estimator, eng.today, eng.settings); led.run(keep); out[c.id] = led; }
  return out;
}
function reassignValue(eng, ledgers, moved) {
  let total = 0;
  const ids = Object.keys(ledgers);
  for (const t of [...moved].sort((a, b) => a._d - b._d)) {
    if (!ids.length) break;
    const p = purchaseOf(t);
    let bestId = null, bestVal = null;
    for (const id of ids) { const v = ledgers[id].evaluate(p, t._d).value; if (bestVal === null || v > bestVal) { bestId = id; bestVal = v; } }
    total += ledgers[bestId].commit(p, t._d).value;
  }
  return total;
}
function reviewCards(eng, feeEvents, months = 12) {
  const start = eng.today - pyRound(months * 30.44);
  const inWindow = eng.transactions.filter(t => t._d >= start && t.amount > 0);
  const out = [];
  for (const card of eng.wallet) {
    if (!card.active) continue;
    const terms = eng.termsFor(card), led = eng.ledgers[card.id];
    const mine = led.results.filter(r => r.txn._d >= start && r.txn.amount > 0);
    const value = mine.reduce((s, r) => s + rewardValue(terms, r.reward, eng.settings), 0);
    const others = eng.activeCards().filter(c => c.id !== card.id);
    const moved = inWindow.filter(t => t.card_id === card.id);
    const keep = eng.transactions.filter(t => t.card_id !== card.id);
    const alt = moved.length ? reassignValue(eng, freshLedgers(eng, others, keep), moved) : 0;
    let fee = card.annual_fee_amount !== null ? card.annual_fee_amount : (terms.annual_fee || 0);
    let checked = 0, charged = 0;
    if (terms.monthly_fee) { [checked, charged] = monthlyFeeHistory(led, terms.monthly_fee, start, eng.today); fee += charged * terms.monthly_fee.amount; }
    const decided = feeEvents.filter(e => e.card_id === card.id && ['waived', 'paid', 'paid_for_bonus'].includes(e.outcome));
    const waiverRate = decided.length ? decided.filter(e => e.outcome === 'waived').length / decided.length : null;
    let held = null;
    if (card._approved !== null) { const [ty, tm] = parts(eng.today), [ay, am] = parts(card._approved); held = (ty - ay) * 12 + tm - am; }
    const rv = { card, terms, months_held: held, txn_count: mine.length, spend: mine.reduce((s, r) => s + r.txn.amount, 0),
      reward: mine.reduce((s, r) => s + r.reward, 0), value, annual_fee: Number(fee), incremental_value: value - alt,
      waiver_rate: waiverRate, cap_full_windows: 0, overflow_spend: 0, min_missed_windows: 0,
      fee_months_checked: checked, fee_months_charged: charged, recommendation: 'REVIEW', reasons: [] };
    rv.net_value = rv.incremental_value - rv.annual_fee;
    capAndMinHistory(eng, led, rv, start);
    recommend(rv);
    out.push(rv);
  }
  return out.map((r, i) => [r, i]).sort((a, b) => b[0].net_value - a[0].net_value || a[1] - b[1]).map(x => x[0]);
}
function capAndMinHistory(eng, led, rv, start) {
  for (const rule of led.terms.bonuses) {
    if (rule.requires_selection && !led.selections.has(rule.requires_selection)) continue;
    if (rule.cap && rule.cap.unit === 'spend') {
      let p = previousPeriod(led.period(rule.cap.period, eng.today), led.card.statement_day, led.card._approved);
      while (p.end >= start) {
        const used = led.capUsed.get(`${rule.cap.group}|${p.key}`) || 0;
        if (used >= rule.cap.amount - EPS) { rv.cap_full_windows += 1; rv.overflow_spend += used - rule.cap.amount; }
        p = previousPeriod(p, led.card.statement_day, led.card._approved);
      }
    }
  }
  const missed = new Set();
  for (const r of led.results)
    if (r.status === 'bonus_min_unmet' && !r.provisional && r.txn._d >= start)
      missed.add(`${r.rule ? r.rule.group : ''}|${led.period(led.primaryWindowKind(), r.basis).key}`);
  rv.min_missed_windows = missed.size;
}
function recommend(rv) {
  const reasons = rv.reasons, fee = rv.annual_fee;
  const likelyWaived = rv.waiver_rate !== null && rv.waiver_rate >= 0.5;
  if (rv.months_held !== null && rv.months_held < 4) {
    rv.recommendation = 'NEW'; reasons.push('Held under 4 months - review again after a few statement cycles.');
  } else if (rv.txn_count === 0) {
    rv.recommendation = fee > 0 ? 'DROP' : 'KEEP (BACKUP)'; reasons.push('No spend on this card in the review period.');
    if (fee > 0) reasons.push('Cancel before the annual fee bills (after moving any points out), unless you want it for credit history.');
  } else if (rv.net_value >= 0) {
    rv.recommendation = 'KEEP';
    reasons.push(`Adds about ${money(rv.incremental_value, 0)} a year over your next-best cards` + (fee ? `, more than its ${money(fee, 0)} fee.` : '.'));
  } else if (rv.incremental_value > 0) {
    rv.recommendation = 'KEEP IF WAIVED';
    reasons.push(`Adds ${money(rv.incremental_value, 0)} a year but the fee is ${money(fee, 0)}: worth keeping only if the annual fee is waived.`);
    if (likelyWaived) reasons.push(`Your waiver success rate on this card is ${pyRound(rv.waiver_rate * 100)}%.`);
  } else { rv.recommendation = 'DROP'; reasons.push('Your other cards would earn as much on this spend.'); }
  if (rv.cap_full_windows) reasons.push(`Bonus cap was maxed in ${rv.cap_full_windows} window(s) with about ${money(rv.overflow_spend, 0)} of spend beyond it - a second card for that category would help.`);
  if (rv.min_missed_windows) reasons.push(`Minimum spend missed in ${rv.min_missed_windows} window(s); consolidate spend on this card or move it elsewhere.`);
  const mf = rv.terms.monthly_fee;
  if (mf && rv.fee_months_checked) {
    if (rv.fee_months_charged) reasons.push(`The ${money(mf.amount)} monthly fee would have applied in ${rv.fee_months_charged} of ${rv.fee_months_checked} tracked month(s) (${money(rv.fee_months_charged * mf.amount)}, counted in the fee above).`);
    else reasons.push(`Monthly fee waived in all ${rv.fee_months_checked} tracked month(s).`);
  }
  if (rv.terms.confidence === 'low') reasons.push('Card terms in the catalog are low-confidence: verify on the Card terms page.');
}
function bestSelection(terms, txns) {
  const scores = terms.selectable_categories.map((cat, i) => {
    let spend = 0;
    for (const t of txns) { const [st, rule] = terms.classify(t, [cat]); if (st === 'bonus' && rule && rule.requires_selection === cat) spend += t.amount; }
    return [cat, spend, i];
  });
  return scores.sort((a, b) => b[1] - a[1] || a[2] - b[2]).map(s => s[0]).slice(0, Math.max(terms.max_selections, 1));
}
function suggestAdditions(eng, months = 12, limit = 3) {
  const start = eng.today - pyRound(months * 30.44);
  const held = new Set(eng.wallet.filter(c => c.active).map(c => c.catalog_id));
  const txns = eng.transactions.filter(t => t._d >= start && t.amount > 0);
  if (!txns.length) return [];
  const cur = {};
  for (const t of txns) { const r = eng.resultByTxn[t.id]; cur[t.id] = r ? rewardValue(eng.ledgers[t.card_id].terms, r.reward, eng.settings) : 0; }
  const out = [];
  for (const [cid, terms] of Object.entries(eng.catalog)) {
    if (held.has(cid) || cid === 'generic') continue;
    const fake = normCard({ catalog_id: cid, nickname: terms.name, id: `what-if-${cid}`, statement_day: 1 });
    if (terms.selectable_categories.length) fake.selected_categories = bestSelection(terms, txns);
    const led = new CardLedger(fake, terms, eng.estimator, eng.today, eng.settings);
    led.run([]);
    let gain = 0, moved = 0;
    for (const t of [...txns].sort((a, b) => a._d - b._d)) {
      const p = purchaseOf(t), ev = led.evaluate(p, t._d);
      if (ev.value > cur[t.id] + 0.01) { led.commit(p, t._d); gain += ev.value - cur[t.id]; moved += t.amount; }
    }
    const fee = Number(terms.annual_fee || 0), annual = gain * 12 / months;
    out.push({ terms, extra_value: annual, annual_fee: fee, moved_spend: moved * 12 / months, net: annual - fee });
  }
  return out.map((s, i) => [s, i]).sort((a, b) => b[0].net - a[0].net || a[1] - b[1]).map(x => x[0]).filter(s => s.net > 0).slice(0, limit);
}

// ---------------------------------------------------------------- alerts
const LEVELS = { urgent: 0, warning: 1, info: 2 };
function staleness(terms, today, days) { if (terms.last_verified === null) return [null, true]; const age = today - terms.last_verified; return [age, age > days]; }
function collectAlerts(eng, feeEvents) {
  const out = [], today = eng.today, A = (level, title, detail, card_id = '', kind = '') => out.push({ level, title, detail, card_id, kind });
  let verdicts = null;
  for (const card of eng.activeCards()) {
    const st = annualFeeStatus(eng, feeEvents, card), label = eng.cardLabel(card.id);
    if (st.status === 'upcoming' || st.status === 'billed') {
      if (verdicts === null) {
        verdicts = {};
        for (const rv of reviewCards(eng, feeEvents)) verdicts[rv.card.id] = rv.reasons.length ? ` Card review says ${rv.recommendation}: ${rv.reasons[0]}` : ` Card review says ${rv.recommendation}.`;
      }
      const detail = `${st.message} ${st.tip}${verdicts[card.id] || ''}`;
      if (st.status === 'upcoming') A('warning', `Annual fee soon: ${label}`, detail, card.id, 'af');
      else A('urgent', `Annual fee billed: ${label}`, detail, card.id, 'af');
    } else if (st.status === 'none') A('info', `No annual-fee date: ${label}`, st.message, card.id, 'af');
  }
  for (const due of paymentDues(eng)) if (due.status === 'soon')
    A(due.days_until <= 2 ? 'urgent' : 'warning', `Payment due ${fmt(due.due_date, '%a %d %b')}: ${eng.cardLabel(due.card.id)}`,
      `Statement of ${fmt(due.statement_date, '%d %b')} (about ${money(due.statement_spend)} tracked). Pay in full to avoid interest.`, due.card.id, 'payment');
  for (const th of allThresholds(eng)) {
    const label = eng.cardLabel(th.card_id), days = th.daysLeft(today);
    if (['min', 'custom_min', 'welcome'].includes(th.kind) && th.status === 'unmet' && th.used > 0) {
      A(days <= 5 ? 'urgent' : days <= 14 ? 'warning' : 'info', `${money(th.remaining, 0)} to go: ${th.label} - ${label}`,
        `${money(th.used, 0)} of ${money(th.limit, 0)} in ${th.period.label}; ${days} day(s) left.`, th.card_id, 'min');
    } else if (th.kind === 'cap' && ['warn', 'full'].includes(th.status)) {
      A(th.status === 'full' ? 'warning' : 'info', `${th.label.split(':')[0]}: ${label}`,
        th.status === 'full' ? 'Cap reached - switch cards for this category.' : `Only ${money(th.remaining, 0)} of bonus cap left (${th.period.label}).`, th.card_id, 'cap');
    } else if (th.kind === 'fee_waiver' && th.status === 'unmet' && days <= 10) {
      A(days <= 3 ? 'urgent' : 'warning', `Avoid the monthly fee: ${label}`, `${th.note} ${days} day(s) left.`, th.card_id, 'fee');
    } else if (th.kind === 'custom_max' && ['warn', 'over'].includes(th.status)) {
      A('warning', `Your limit on ${label}`, `${money(th.used, 0)} of ${money(th.limit, 0)} (${th.period.label}).`, th.card_id, 'custom');
    }
    if (th.at_risk > 0) A('info', `Pending spend may slip into next window: ${label}`,
      `${money(th.at_risk)} not yet posted could land after ${fmt(th.period.end, '%d %b')} (${th.label}).`, th.card_id, 'posting');
  }
  const mb = monthBudget(eng);
  if (mb.total.budget > 0) {
    if (mb.total.status === 'over') A('urgent', 'Monthly budget exceeded', `${money(mb.total.spent, 0)} spent vs ${money(mb.total.budget, 0)}.`, '', 'budget');
    else if (['trending_over', 'warn'].includes(mb.total.status))
      A('warning', 'Budget trending over', `${money(mb.total.spent, 0)} spent; on pace for ${money(mb.total.projected, 0)} vs ${money(mb.total.budget, 0)}.`, '', 'budget');
  }
  for (const line of mb.categories) if (line.status === 'over') A('warning', `${line.name} over budget`, `${money(line.spent, 0)} of ${money(line.budget, 0)}.`, '', 'budget');
  const staleDays = parseInt(eng.settings.stale_terms_days ?? 90, 10);
  for (const cid of [...new Set(eng.activeCards().map(c => c.catalog_id))].sort()) {
    const terms = eng.catalog[cid];
    if (!terms) continue;
    const [age, stale] = staleness(terms, today, staleDays);
    if (stale) A('info', `Card terms may be out of date: ${terms.name}`, `Last verified ${age} days ago. Check the Card terms page.`, '', 'terms');
  }
  const [, tm, td] = parts(today);
  if ([1, 4, 7, 10].includes(tm) && td <= 7 && eng.activeCards().length)
    A('info', 'Quarterly card review', 'A new quarter: open Card review to see which cards are still worth keeping and whether a different card would earn more on your spending.', '', 'review');
  return out.map((a, i) => [a, i]).sort((a, b) => LEVELS[a[0].level] - LEVELS[b[0].level] || a[1] - b[1]).map(x => x[0]);
}

// ---------------------------------------------------------------- MCC lookup
const CONF = { confirmed: 0, high: 1, medium: 2, low: 3, guess: 4 };
const SUFFIXES = /\b(pte|ltd|limited|llp|inc|co|corp|corporation|company|singapore|sg|sgp|the)\b\.?/gi;
function normaliseMerchant(name) {
  let s = (name || '').toLowerCase();
  s = s.replace(/[*#]+/g, ' ').replace(SUFFIXES, ' ').replace(/[^a-z0-9&+.' /-]/g, ' ');
  return s.replace(/\s+/g, ' ').trim();
}
const KEYWORDS = [
  ['\\b(hospital|medical cent(re|er))\\b', '8062', 'Hospital'],
  ['\\b(clinic|polyclinic|doctor|gp|physician|medical)\\b', '8011', 'Doctors / clinics'],
  ['\\b(dental|dentist)\\b', '8021', 'Dentists'],
  ['\\b(pharmacy|chemist|drugstore)\\b', '5912', 'Pharmacy'],
  ['\\b(optical|optician|optometr)\\w*', '8043', 'Opticians'],
  ['\\b(vet|veterinary|animal clinic)\\b', '0742', 'Veterinary'],
  ['\\b(hotel|resort|inn|hostel|motel|suites)\\b', '7011', 'Hotels (brand hotels may use 3501-3999)'],
  ['\\b(airline|airways|air lines)\\b', '4511', 'Airlines (brand airlines use 3000-3350)'],
  ['\\b(travel|tours?|holidays)\\b', '4722', 'Travel agency'],
  ['\\b(car rental|rent a car|rent-a-car)\\b', '7512', 'Car rental'],
  ['\\b(taxi|cab|limousine|limo|ride)\\b', '4121', 'Taxi / ride-hailing'],
  ['\\b(parking|car ?park)\\b', '7523', 'Parking'],
  ['\\b(petrol|fuel|gas station|service station)\\b', '5541', 'Petrol station'],
  ['\\b(supermarket|hypermarket|grocer|grocery|mart)\\b', '5411', 'Supermarket'],
  ['\\b(bakery|bakehouse|patisserie|cake)\\b', '5462', 'Bakery'],
  ['\\b(bar|pub|lounge|wine bar)\\b', '5813', 'Bars'],
  ['\\b(coffee|cafe|kopi|bubble tea|boba|tea house)\\b', '5814', 'Cafe / fast food'],
  ['\\b(restaurant|bistro|dining|kitchen|eatery|grill|steakhouse|sushi|ramen|hotpot|zi char|seafood|food|noodle|dim sum|bbq)\\b', '5812', 'Restaurant'],
  ['\\b(fast food|burger|pizza|fried chicken)\\b', '5814', 'Fast food'],
  ['\\b(florist|flower)\\w*', '5992', 'Florist'],
  ['\\b(salon|hair|barber|nail)\\b', '7230', 'Beauty / hair salon'],
  ['\\b(spa|massage|facial|wellness)\\b', '7298', 'Health & beauty spa'],
  ['\\b(gym|fitness|yoga|pilates|crossfit)\\b', '7997', 'Clubs / fitness'],
  ['\\b(cinema|cineplex|movie)\\b', '7832', 'Cinema'],
  ['\\b(school|tuition|academy|enrichment|learning cent(re|er)|education)\\b', '8299', 'Education (often excluded)'],
  ['\\b(university|polytechnic|college)\\b', '8220', 'Colleges & universities (often excluded)'],
  ['\\b(childcare|child care|preschool|kindergarten|infant care)\\b', '8351', 'Child care'],
  ['\\b(insurance|assurance)\\b', '6300', 'Insurance (often excluded)'],
  ['\\b(town council|ministry|government|authority)\\b', '9399', 'Government services (excluded)'],
  ['\\b(charity|foundation|donation)\\b', '8398', 'Charity (excluded)'],
  ['\\b(church|temple|mosque)\\b', '8661', 'Religious organisation (excluded)'],
  ['\\b(telco|mobile plan|broadband|fibre)\\b', '4814', 'Telecom'],
  ['\\b(electronics|digital|gadgets?|computer)\\b', '5732', 'Electronics'],
  ['\\b(furniture|mattress|sofa)\\b', '5712', 'Furniture'],
  ['\\b(book|books|bookstore)\\b', '5942', 'Bookstore'],
  ['\\b(toys?|hobby)\\b', '5945', 'Toys & hobby'],
  ['\\b(jewel|jewelry|jewellery|gold)\\w*', '5944', 'Jewellery'],
  ['\\b(shoes?|footwear)\\b', '5661', 'Shoe store'],
  ['\\b(fashion|boutique|apparel|clothing|wear)\\b', '5651', 'Clothing'],
  ['\\b(cosmetics?|beauty|skincare)\\b', '5977', 'Cosmetics'],
  ['\\b(pet|pets)\\b', '5995', 'Pet shop'],
  ['\\b(laundry|dry clean)\\w*', '7210', 'Laundry'],
  ['\\b(courier|logistics|delivery service)\\b', '4215', 'Courier'],
  ['\\b(hardware|diy|paint)\\b', '5251', 'Hardware'],
  ['\\b(top ?up|e-?wallet|wallet load)\\b', '6540', 'Stored-value top-up (excluded)'],
].map(([p, mcc, label]) => [new RegExp(p), mcc, label]);
const GENERIC = new Set(('airlines airline air airways hotels hotel inns inn resorts resort rent a car rental the and & international lines suites group of de la le motel motels lodge lodges singapore china japan thai malaysia malaysian korean america american british pacific asia asian national royal eastern western southern northern united express city grand park world new golden garden plaza regal star sun ocean sea').split(' '));
function brandCandidates(key) {
  const words = new Set(key.match(/[a-z0-9-]+/g) || []);
  const found = [];
  for (const [mcc, info] of MCC) {
    const n = parseInt(mcc, 10);
    if (n < 3000 || n > 3999) continue;
    const desc = info.description.toLowerCase();
    if (key.includes(desc) && desc.length >= 5) { found.push([mcc, info.description]); continue; }
    const tokens = (desc.match(/[a-z0-9-]+/g) || []).filter(w => !GENERIC.has(w));
    if (tokens.length && tokens.every(t => words.has(t)) && Math.max(...tokens.map(t => t.length)) >= 5) found.push([mcc, info.description]);
  }
  const out = [];
  for (const [mcc, desc] of found.slice(0, 3)) {
    const n = parseInt(mcc, 10), generic = n <= 3350 ? '4511' : n <= 3500 ? '7512' : '7011';
    out.push({ mcc, description: desc, confidence: 'medium', source: 'Visa/Mastercard brand MCC list', note: `Charges are often processed under the generic code ${generic} instead.` });
    out.push({ mcc: generic, description: mccDescription(generic), confidence: 'medium', source: 'Generic code for this type', note: '' });
  }
  return out;
}
function mccLookup(merchant, mappings) {
  const key = normaliseMerchant(merchant);
  if (!key) return [];
  const out = [];
  for (const m of mappings || []) {
    if (m.deleted || !m.merchant_key) continue;
    if (m.merchant_key === key || (m.merchant_key.length >= 4 && key.includes(m.merchant_key))) {
      const conf = m.source === 'confirmed';
      out.push({ mcc: m.mcc, description: mccDescription(m.mcc), confidence: conf ? 'confirmed' : 'medium', source: conf ? 'Confirmed by you' : `Saved (${m.source})`, note: m.notes || '' });
    }
  }
  const padded = ` ${key} `;
  for (const h of DATA.merchants) {
    if (h.patterns.some(p => padded.includes(p.toLowerCase()) || key.includes(p.toLowerCase()))) {
      out.push({ mcc: h.mcc, description: mccDescription(h.mcc), confidence: h.confidence || 'medium', source: `Curated: ${h.name}`, note: h.note || '' });
      for (const alt of h.alternates || []) out.push({ mcc: alt, description: mccDescription(alt), confidence: 'low', source: `Curated alternate: ${h.name}`, note: '' });
      break;
    }
  }
  out.push(...brandCandidates(key));
  for (const [re, mcc, label] of KEYWORDS) if (re.test(key)) out.push({ mcc, description: mccDescription(mcc), confidence: 'guess', source: `Keyword rule: ${label}`, note: '' });
  const best = new Map(), order = [];
  for (const c of out) {
    const cur = best.get(c.mcc);
    if (!cur || CONF[c.confidence] < CONF[cur.confidence]) best.set(c.mcc, c);
    if (!order.includes(c.mcc)) order.push(c.mcc);
  }
  return [...best.values()].sort((a, b) => CONF[a.confidence] - CONF[b.confidence] || order.indexOf(a.mcc) - order.indexOf(b.mcc)).slice(0, 6);
}
function searchMcc(query, limit = 25) {
  const q = (query || '').trim().toLowerCase();
  if (!q) return [];
  const rows = [];
  for (const [mcc, info] of MCC) if (mcc.startsWith(q) || info.description.toLowerCase().includes(q) || info.range.toLowerCase().includes(q)) rows.push([mcc, info.description]);
  return rows.slice(0, limit);
}

// ---------------------------------------------------------------- calendar
function icsEsc(s) { return s.replace(/\\/g, '\\\\').replace(/;/g, '\\;').replace(/,/g, '\\,').replace(/\n/g, '\\n'); }
function icsFold(line) {
  const enc = new TextEncoder();
  if (enc.encode(line).length <= 75) return line;
  const partsOut = []; let cur = '', len = 0;
  for (const ch of line) {
    const b = enc.encode(ch).length;
    if (len + b > (partsOut.length ? 74 : 75)) { partsOut.push(cur); cur = ''; len = 0; }
    cur += ch; len += b;
  }
  partsOut.push(cur);
  return partsOut.join('\r\n ');
}
function buildCalendar(eng) {
  const stamp = new Date().toISOString().replace(/[-:]/g, '').replace(/\.\d+Z$/, 'Z');
  const ymd = n => fmt(n, '%Y%m%d');
  const lines = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Card Tracker//EN', 'CALSCALE:GREGORIAN', 'X-WR-CALNAME:Credit cards'];
  const ev = (uid, day, summary, desc, alarms) => {
    lines.push('BEGIN:VEVENT', `UID:${uid}@card-tracker`, `DTSTAMP:${stamp}`, `DTSTART;VALUE=DATE:${ymd(day)}`, `DTEND;VALUE=DATE:${ymd(day + 1)}`,
      `SUMMARY:${icsEsc(summary)}`, `DESCRIPTION:${icsEsc(desc)}`, 'TRANSP:TRANSPARENT');
    for (const a of alarms) lines.push('BEGIN:VALARM', 'ACTION:DISPLAY', `DESCRIPTION:${icsEsc(summary)}`, `TRIGGER:-P${a}D`, 'END:VALARM');
    lines.push('END:VEVENT');
  };
  const lead = parseInt(eng.settings.af_alert_days ?? 30, 10);
  for (const card of eng.activeCards()) {
    const label = eng.cardLabel(card.id), terms = eng.termsFor(card);
    const fee = card.annual_fee_amount !== null ? card.annual_fee_amount : terms.annual_fee;
    if (card._af !== null && fee !== 0)
      ev(`${card.id}-af-${ymd(card._af)}`, card._af, `Annual fee: ${label} (${fee ? money(fee) : 'annual fee'})`, 'Ask the bank to waive the annual fee. Log the outcome in the tracker.', [lead, 7]);
    if (card._wd !== null && card.welcome_min_spend)
      ev(`${card.id}-welcome-${ymd(card._wd)}`, card._wd, `Welcome-offer deadline: ${label}`, `Spend ${money(card.welcome_min_spend, 0)} by today for: ${card.welcome_reward}`, [14, 3]);
  }
  for (const due of paymentDues(eng))
    ev(`${due.card.id}-due-${ymd(due.due_date)}`, due.due_date, `Card payment due: ${eng.cardLabel(due.card.id)}`, `Statement of ${fmt(due.statement_date, '%d %b %Y')}. Pay in full to avoid interest.`, [3]);
  lines.push('END:VCALENDAR');
  return lines.map(icsFold).join('\r\n') + '\r\n';
}

const API = { DATA, EPS, pyRound, money, num, dn, iso, fmt, parts, dim, clampDay, todayLocal, addYears, PERIODS, PERIOD_LABELS,
  periodFor, previousPeriod, mccDescription, normaliseMcc, loadCatalog, validateCard, bankProfile, categoryForMcc, categoryNames,
  isBusinessDay, addBusinessDays, businessDaysBetween, channelGroup, PostingEstimator, CHANNELS, DEFAULT_SETTINGS, CardLedger,
  Engine, rewardValue, cardThresholds, allThresholds, lastWindowSummary, monthBudget, monthlyHistory, annualFeeStatus, normFee,
  paymentDues, monthlyFeeText, reviewCards, suggestAdditions, collectAlerts, staleness, normaliseMerchant, mccLookup, searchMcc, buildCalendar };
g.CardEngine = API;
if (typeof module !== 'undefined') module.exports = API;
})(typeof window !== 'undefined' ? window : globalThis);
