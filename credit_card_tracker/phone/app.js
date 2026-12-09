/* Card Tracker phone page: storage, pages and forms on top of engine.js. */
{
'use strict';
const E = window.CardEngine;
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const newId = () => (crypto.randomUUID ? crypto.randomUUID().replace(/-/g, '') : Date.now().toString(16) + Math.random().toString(16).slice(2));
const stamp = () => new Date().toISOString();
const today = () => E.todayLocal();
const toNum = v => { if (v === null || v === undefined || v === '') return null; const n = parseFloat(String(v).replace(/S\$|[,\s$]/g, '')); return isFinite(n) ? n : null; };
const M = (x, nd = 2) => E.money(x, nd);
const D = (s, p = '%d %b %Y') => (s === null || s === undefined || s === '' ? '' : E.fmt(typeof s === 'number' ? s : E.dn(s), p));
const plural = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;

// ------------------------------------------------------------ record shapes (same fields as the desktop app)
const TXN = { txn_date: '', amount: 0, merchant: '', card_id: '', id: '', mcc: '', category: '', channel: 'in_person', foreign_currency: false,
  original_currency: '', original_amount: null, spent_by: '', status: 'pending', posted_date: null, mcc_confirmed: false,
  exclude_from_budget: false, notes: '', created_at: '', updated_at: '', deleted: false };
const CARD = { catalog_id: '', nickname: '', id: '', holder: '', last4: '', statement_day: 1, payment_due_days: null, annual_fee_date: null,
  annual_fee_amount: null, approved_date: null, credit_limit: null, selected_categories: [], custom_min_spend: null, custom_max_spend: null,
  custom_period: 'statement_month', welcome_min_spend: null, welcome_deadline: null, welcome_reward: '', active: true, notes: '',
  created_at: '', updated_at: '', deleted: false };
const FEE = { card_id: '', fee_date: '', outcome: 'pending', id: '', amount: null, resolved_on: null, channel: '', notes: '', created_at: '', updated_at: '', deleted: false };
const MAP = { merchant_key: '', mcc: '', id: '', merchant_display: '', channel: '', source: 'confirmed', notes: '', created_at: '', updated_at: '', deleted: false };
function shape(defs, r) {
  const o = {};
  for (const k in defs) {
    const v = r ? r[k] : undefined;
    o[k] = v === undefined ? (Array.isArray(defs[k]) ? [] : defs[k]) : v;
  }
  if (Array.isArray(defs.selected_categories) && !Array.isArray(o.selected_categories)) o.selected_categories = [];
  return o;
}
const blank = () => ({ wallet: {}, tx: {}, fees: {}, maps: {}, overrides: {}, settings: {}, months: new Set() });

// ------------------------------------------------------------ app state
const S = {
  mode: 'loading', // db | local | sample
  real: blank(), sample: null, me: '', uid: null, readOnly: false, slow: false,
  month: null, editTxn: null, editCard: null, which: { mccManual: false, ai: null }, reviewMonths: 12,
};
const data = () => (S.mode === 'sample' ? S.sample : S.real);
const settings = () => Object.assign({}, E.DEFAULT_SETTINGS, data().settings);
const users = () => { const u = settings().users; return Array.isArray(u) && u.length ? u.map(String) : ['Me', 'Spouse']; };
let eng = null, engErr = null, caps = { db: null, user: null, sample: null, downloads: null };

function rebuild() {
  const d = data();
  try {
    eng = new E.Engine({ wallet: Object.values(d.wallet), transactions: Object.values(d.tx), settings: settings(), overrides: d.overrides, today: today() });
    engErr = null;
  } catch (e) { engErr = e; console.error(e); }
}
const feeList = () => Object.values(data().fees).filter(e => !e.deleted).map(E.normFee);
const mapList = () => Object.values(data().maps).filter(m => !m.deleted);

// ------------------------------------------------------------ storage: shared db, this device, or the sample
const LOCAL_KEY = 'card-tracker-local-v1';
const queues = {};
function queued(key, fn) { const p = (queues[key] || Promise.resolve()).catch(() => {}).then(fn); queues[key] = p; return p; }
function saveLocal() {
  try {
    const r = S.real;
    localStorage.setItem(LOCAL_KEY, JSON.stringify({ wallet: r.wallet, tx: r.tx, fees: r.fees, maps: r.maps, overrides: r.overrides, settings: r.settings, me: S.me }));
  } catch (e) { toast('Could not save on this device: storage is unavailable.'); }
}
function loadLocal() {
  try {
    const j = JSON.parse(localStorage.getItem(LOCAL_KEY) || 'null');
    if (j) { Object.assign(S.real, { wallet: j.wallet || {}, tx: j.tx || {}, fees: j.fees || {}, maps: j.maps || {}, overrides: j.overrides || {}, settings: j.settings || {} }); S.me = j.me || ''; }
  } catch (e) { /* start empty */ }
}
function writeError(e) {
  console.error(e);
  const code = e && e.code;
  if (code === 'invalid_argument' && !S.readOnly && S.mode === 'db') {
    S.readOnly = true; showBanner();
    toast('You can view this tracker but not change it. Ask the owner to share it with you as a Contributor.');
  } else if (code === 'quota_exceeded') toast('Shared storage is full. Export a backup, then delete old transactions.');
  else if (code === 'resource_exhausted' || code === 'rate_limited') toast('Too many changes at once. Wait a moment and try again.');
  else toast('Could not save that change. Check your connection and try again.');
  throw e;
}

const Store = {
  async put(kind, rec, prevMonth) { // kind: wallet | fees | maps | tx
    if (S.readOnly && S.mode === 'db') { toast('This tracker is view-only for you.'); throw new Error('read only'); }
    rec = Object.assign({}, rec, { updated_at: stamp() });
    if (S.mode === 'sample') { S.sample[kind][rec.id] = rec; if (kind === 'tx' && rec.deleted) delete S.sample.tx[rec.id]; changed(); sampleNudge(); return; }
    if (S.mode === 'local') { if (kind === 'tx' && rec.deleted) delete S.real.tx[rec.id]; else S.real[kind][rec.id] = rec; saveLocal(); changed(); return; }
    const db = caps.db;
    try {
      if (kind === 'tx') {
        const month = String(rec.txn_date).slice(0, 7);
        await txItems(month, { [rec.id]: rec.deleted ? null : rec });
        if (prevMonth && prevMonth !== month) await txItems(prevMonth, { [rec.id]: null });
      } else {
        const col = { wallet: 'wallet', fees: 'fees', maps: 'mcc' }[kind];
        const ref = db.collection(col).doc(rec.id);
        await queued(ref.path, () => (rec.deleted ? ref.delete() : ref.set(rec)));
      }
    } catch (e) { writeError(e); }
  },
  async txBulk(recs) { // import: one write per month
    const by = {};
    for (const r of recs) (by[String(r.txn_date).slice(0, 7)] ||= {})[r.id] = r;
    if (S.mode !== 'db') { for (const r of recs) data().tx[r.id] = r; if (S.mode === 'local') saveLocal(); changed(); return; }
    try { for (const [m, items] of Object.entries(by)) await txItems(m, items); } catch (e) { writeError(e); }
  },
  async settings(obj) {
    const clean = JSON.parse(JSON.stringify(obj));
    if (S.mode !== 'db') { data().settings = clean; if (S.mode === 'local') saveLocal(); changed(); return; }
    const ref = caps.db.doc('config/settings');
    try { await queued(ref.path, () => ref.set(clean)); } catch (e) { writeError(e); }
  },
  async override(cid, card) {
    if (S.mode !== 'db') { if (card) data().overrides[cid] = card; else delete data().overrides[cid]; if (S.mode === 'local') saveLocal(); changed(); return; }
    const ref = caps.db.collection('terms').doc(cid);
    try { await queued(ref.path, () => (card ? ref.set({ card, updated_at: stamp() }) : ref.delete())); } catch (e) { writeError(e); }
  },
  async me(name) {
    S.me = name;
    if (S.mode === 'db' && S.uid) { const ref = caps.db.doc(`data/users/${S.uid}/prefs`); queued(ref.path, () => ref.set({ me: name })).catch(e => console.warn(e)); }
    else { if (S.mode === 'local') saveLocal(); try { localStorage.setItem('card-tracker-me', name); } catch (e) { /* ignore */ } }
    render();
  },
  async eraseAll() {
    if (S.mode !== 'db') { S.real = blank(); if (S.mode === 'local') saveLocal(); changed(); return; }
    const db = caps.db, r = S.real;
    try {
      for (const id of Object.keys(r.wallet)) await db.collection('wallet').doc(id).delete();
      for (const m of r.months) await db.collection('tx').doc(m).delete();
      for (const id of Object.keys(r.fees)) await db.collection('fees').doc(id).delete();
      for (const id of Object.keys(r.maps)) await db.collection('mcc').doc(id).delete();
      for (const id of Object.keys(r.overrides)) await db.collection('terms').doc(id).delete();
      await db.doc('config/settings').delete();
    } catch (e) { writeError(e); }
  },
};
async function txItems(month, items) {
  if (!/^\d{4}-\d{2}$/.test(month)) throw new Error('bad month ' + month);
  const ref = caps.db.collection('tx').doc(month);
  return queued(ref.path, async () => {
    // update merges one transaction into the month; set would replace the whole month
    if (S.real.months.has(month)) return ref.update({ items });
    const snap = await ref.get();
    if (snap.exists) return ref.update({ items });
    const live = Object.fromEntries(Object.entries(items).filter(([, v]) => v));
    if (Object.keys(live).length) return ref.set({ items: live });
  });
}

let changeTimer = null;
function changed() { if (!S.ready) return; clearTimeout(changeTimer); changeTimer = setTimeout(() => { rebuild(); refresh(); }, 40); }

async function boot() {
  const c = window.claude;
  if (c && typeof c.use === 'function') {
    const [db, user, sample, downloads] = await Promise.all(['db', 'user', 'sample', 'downloads'].map(n => c.use(n).catch(() => null)));
    caps = { db, user, sample, downloads };
  }
  if (caps.db) startDb(); else startLocal();
}
function startLocal() {
  S.mode = 'local'; loadLocal();
  try { S.me = S.me || localStorage.getItem('card-tracker-me') || ''; } catch (e) { /* ignore */ }
  afterLoad();
}
async function startDb() {
  S.mode = 'db';
  const db = caps.db, user = caps.user;
  try { S.uid = user ? await user.id() : null; } catch (e) { S.uid = null; }
  try { if (user && (await user.can('data.write')) === false) S.readOnly = true; } catch (e) { /* not told: keep inputs */ }
  const pending = new Set(['wallet', 'tx', 'fees', 'mcc', 'terms', 'settings']);
  let first = true;
  const done = (name, snap) => {
    if (snap && snap.metadata && snap.metadata.fromCache) return;
    pending.delete(name);
    if (!pending.size && first) { first = false; clearTimeout(slowTimer); S.slow = false; afterLoad(); }
  };
  const fail = name => e => { console.warn(name, e); pending.delete(name); if (!pending.size && first) { first = false; afterLoad(); } };
  const slowTimer = setTimeout(() => { if (first) { S.slow = true; first = false; afterLoad(); } }, 10000);
  const col = (path, name, fill) => db.collection(path).onSnapshot(snap => { fill(snap); done(name, snap); changed(); }, fail(name));
  col('wallet', 'wallet', s => { S.real.wallet = Object.fromEntries(s.docs.map(d => [d.id, shape(CARD, Object.assign({}, d.data(), { id: d.id }))])); });
  col('fees', 'fees', s => { S.real.fees = Object.fromEntries(s.docs.map(d => [d.id, shape(FEE, Object.assign({}, d.data(), { id: d.id }))])); });
  col('mcc', 'mcc', s => { S.real.maps = Object.fromEntries(s.docs.map(d => [d.id, shape(MAP, Object.assign({}, d.data(), { id: d.id }))])); });
  col('terms', 'terms', s => { S.real.overrides = Object.fromEntries(s.docs.filter(d => d.data() && d.data().card).map(d => [d.id, d.data().card])); });
  col('tx', 'tx', s => {
    const tx = {}, months = new Set();
    for (const d of s.docs) {
      months.add(d.id);
      const items = (d.data() || {}).items || {};
      for (const [id, r] of Object.entries(items)) if (r && typeof r === 'object' && !r.deleted) tx[id] = shape(TXN, Object.assign({}, r, { id }));
    }
    S.real.tx = tx; S.real.months = months;
  });
  db.doc('config/settings').onSnapshot(snap => { S.real.settings = snap.exists ? Object.assign({}, snap.data()) : {}; done('settings', snap); changed(); }, fail('settings'));
  if (S.uid) db.doc(`data/users/${S.uid}/prefs`).onSnapshot(snap => { if (snap.exists && snap.data().me) { S.me = String(snap.data().me); changed(); } }, e => console.warn(e));
}
function isEmpty(d) { return !Object.keys(d.wallet).length && !Object.keys(d.tx).length; }
function afterLoad() {
  if (isEmpty(S.real) && S.mode !== 'sample' && !S.leftSample) { S.realMode = S.mode; S.mode = 'sample'; S.sample = makeSample(); }
  S.ready = true; rebuild(); showBanner(); route();
}
function leaveSample(target = 'card') {
  S.leftSample = true; S.mode = S.realMode || 'local'; S.sample = null; S.editCard = null;
  rebuild(); showBanner(); location.hash === '#' + target ? route() : (location.hash = target);
  toast('Your own tracker is ready. Start by adding a card you hold.');
}
// a real change from the spouse while we show the sample moves us onto the real data
function checkRealArrived() { if (S.mode === 'sample' && !isEmpty(S.real)) { S.leftSample = true; S.mode = S.realMode; S.sample = null; rebuild(); showBanner(); } }
let nudged = false;
function sampleNudge() { if (!nudged) { nudged = true; toast('Sample data: changes are not saved. Tap "Start my own" to keep your data.'); } }

// ------------------------------------------------------------ sample household (shown until your first card)
function makeSample() {
  const T = today(), d = blank(), iso = E.iso;
  const [me, sp] = ['Me', 'Spouse'];
  d.settings = { users: [me, sp], monthly_budget: 4500 };
  const cards = [
    ['citi_rewards', 'Citi Rewards', me, '1111', 15, 21, '2024-01-05', {}],
    ['dbs_wwmc', 'DBS WWMC', sp, '2222', 20, 140, '2023-05-01', {}],
    ['uob_preferred_visa', 'UOB PPV', me, '3333', 3, -10, '2022-11-25', {}],
    ['uob_visa_signature', 'UOB VS', sp, '4444', 10, 200, '2024-06-20', { custom_max_spend: 1500 }],
    ['citi_premiermiles', 'Citi PM', me, '5555', 25, 90, '2021-03-01', {}],
  ].map(([catalog_id, nickname, holder, last4, sday, af, approved, extra]) => shape(CARD, Object.assign({ id: 'sample-' + last4, catalog_id, nickname, holder, last4,
    statement_day: sday, annual_fee_date: iso(T + af), approved_date: approved, created_at: stamp() }, extra)));
  for (const c of cards) d.wallet[c.id] = c;
  const P = [['NTUC FairPrice', '5411', 'mobile_contactless', 40, 180, false, 2], ['GrabFood', '5814', 'online', 15, 45, false, 1],
    ['Grab rides', '4121', 'online', 12, 30, false, 1], ['Shopee', '5262', 'online', 20, 120, false, 1], ['Uniqlo', '5651', 'in_person', 40, 150, false, 0],
    ['Din Tai Fung', '5812', 'mobile_contactless', 60, 160, false, 2], ['Shell', '5541', 'contactless_card', 60, 110, false, 3],
    ['Singtel', '4814', 'recurring', 60, 60, false, 4], ['Agoda', '4722', 'online', 200, 600, true, 1], ['Watsons', '5912', 'mobile_contactless', 15, 60, false, 2]];
  let s = 7; const rnd = () => (s = s * 16807 % 2147483647) / 2147483647;
  for (let back = 120; back >= 0; back--) {
    const day = T - back, n = [0, 1, 1, 2, 3][Math.floor(rnd() * 5)];
    for (let k = 0; k < n; k++) {
      const [m, mcc, ch, lo, hi, fx, best] = P[Math.floor(rnd() * P.length)];
      if (mcc === '4722' && rnd() > 0.15) continue;
      const card = rnd() > 0.2 ? cards[best] : cards[Math.floor(rnd() * cards.length)];
      const posted = back > 4, id = 'sample-t' + back + '-' + k;
      d.tx[id] = shape(TXN, { id, txn_date: iso(day), amount: Math.round((lo + rnd() * (hi - lo)) * 100) / 100, merchant: m, card_id: card.id, mcc, channel: ch,
        foreign_currency: fx, spent_by: card.holder, status: posted ? 'posted' : 'pending', mcc_confirmed: back > 30,
        posted_date: posted ? iso(E.addBusinessDays(day, [1, 1, 2, 2, 3][Math.floor(rnd() * 5)])) : null, created_at: stamp() });
    }
  }
  d.fees['sample-f1'] = shape(FEE, { id: 'sample-f1', card_id: 'sample-2222', fee_date: '2025-05-01', outcome: 'waived', resolved_on: '2025-05-03', channel: 'app / digibot' });
  return d;
}

// ------------------------------------------------------------ shared UI bits
const BANK = { citi: ['#2f6fd6', '#0d2f6b'], dbs: ['#d8323f', '#6e0f1c'], uob: ['#3a4fa8', '#121c48'], hsbc: ['#6b7077', '#26292d'],
  ocbc: ['#e3573f', '#7c1d10'], maybank: ['#b98b12', '#5e4304'], dcs: ['#2a9d8f', '#0e3d38'], mari: ['#e07a3f', '#6b2c0c'],
  default: ['#9a86b4', '#43355a'] };
function tone(card) { const t = eng.termsFor(card), [a, b] = BANK[t.bank] || BANK.default; return `--a:${a};--b:${b}`; }
function rewardText(terms, r) {
  if (terms.reward_type === 'cashback') return M(r);
  return `${E.num(r)} ${terms.reward_type === 'points' ? 'pts' : 'miles'}`;
}
const STATUS_TXT = { bonus: 'Bonus rate', base: 'Base rate', bonus_min_unmet: 'Min spend not met', excluded: 'No rewards' };
const STATUS_CLS = { bonus: 'st-ok', base: 'st-info', bonus_min_unmet: 'st-warn', excluded: 'st-bad' };
function thStatus(th) {
  if (th.kind === 'cap') return th.status === 'full' ? ['Cap reached', 'bad'] : [`${M(Math.max(th.remaining, 0), 0)} left`, th.status === 'warn' ? 'warn' : 'ok'];
  if (th.kind === 'fee_waiver') return th.status === 'met' ? ['Fee waived', 'ok'] : [`${M(Math.max(th.remaining, 0), 0)} to go`, 'warn'];
  if (th.kind === 'custom_max') return th.status === 'over' ? ['Over your limit', 'bad'] : [`${M(Math.max(th.remaining, 0), 0)} left`, th.status === 'warn' ? 'warn' : 'ok'];
  return th.status === 'met' ? ['Met', 'ok'] : [`${M(th.remaining, 0)} to go`, 'warn'];
}
function meter(used, limit, pending = 0, cls = '') {
  const w = limit > 0 ? Math.min(used / limit, 1) * 100 : 0;
  const p = limit > 0 ? Math.min(Math.max(pending, 0) / limit * 100, 100 - Math.min(w, 100)) : 0;
  const posted = Math.max(w - p, 0);
  return `<div class="meter"><i class="${cls}" style="width:${posted.toFixed(1)}%"></i>${p > 0.5 ? `<i class="pend" style="width:${p.toFixed(1)}%"></i>` : ''}</div>`;
}
function toast(msg) {
  const t = $('#toast'); t.textContent = msg; t.classList.add('on');
  clearTimeout(toast.t); toast.t = setTimeout(() => t.classList.remove('on'), 4200);
}
function ask(title, msg, ok = 'OK', extraHtml = '') {
  const d = $('#dlg');
  $('#dlg-t').textContent = title; $('#dlg-m').textContent = msg; $('#dlg-ok').textContent = ok; $('#dlg-x').innerHTML = extraHtml;
  return new Promise(res => {
    const close = () => { d.removeEventListener('close', close); res(d.returnValue === 'ok' ? d : null); };
    if (d.open) d.close('cancel');
    d.addEventListener('close', close); d.returnValue = ''; d.showModal();
  });
}
async function download(filename, text) {
  const dl = caps.downloads;
  if (!dl) { toast('Saving files is not available here. Use Copy instead.'); return false; }
  try { await dl.save({ filename, data: text }); return true; }
  catch (e) { if (e && e.code !== 'declined') toast(e.code === 'host_unavailable' ? 'This app cannot save files. Open the page in a browser to save it.' : 'The file was not saved.'); return false; }
}
function showBanner() {
  const chip = $('#store-chip'), b = $('#banner');
  chip.hidden = false; chip.dataset.act = 'go-setup';
  if (S.mode === 'sample') {
    chip.className = 'chip-s sample'; chip.innerHTML = '<b></b>Sample';
    b.innerHTML = `<div class="banner"><p><b>Sample household.</b> Explore freely: nothing here is saved. Your own cards and spending start empty.</p><button class="pri sm" data-act="start">Start my own</button></div>`;
  } else if (S.mode === 'db') {
    chip.className = 'chip-s'; chip.innerHTML = '<b></b>Shared';
    b.innerHTML = S.readOnly ? '<div class="banner"><p>You can view this tracker but not change it. Ask the owner to share it with you as a Contributor or Editor.</p></div>'
      : S.slow ? '<div class="banner"><p>Shared data can\'t be reached yet. What you see may be out of date.</p></div>' : '';
  } else {
    chip.className = 'chip-s local'; chip.innerHTML = '<b></b>This device';
    b.innerHTML = '<div class="banner"><p>Saving on this device only. Open this page from Claude, signed in, to share it with your household.</p></div>';
  }
}

// ------------------------------------------------------------ routing
const PAGES = {};
let cur = null;
function route() {
  const r = location.hash.slice(1);
  cur = PAGES[r] ? r : 'home';
  for (const a of $$('nav.tabs a')) { if (a.dataset.tab === (PAGES[cur].tab || cur)) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current'); }
  if (cur !== 'add') S.editTxn = null;
  if (cur !== 'card') S.editCard = null;
  S.editTerms = false;
  render(true);
  window.scrollTo(0, 0);
}
function render(mount) {
  const v = $('#view');
  if (!S.ready || !cur) return;
  if (engErr) { v.innerHTML = `<div class="panel" style="margin-top:20px"><h3>Something in the saved data could not be read</h3><p class="muted small">${esc(engErr.message)}</p><p class="small">Export a backup from Setup and send it to Claude to fix.</p></div>`; return; }
  const pg = PAGES[cur];
  if (mount) { v.innerHTML = `<div class="pg">${pg.view()}</div>`; if (pg.bind) pg.bind(v.firstElementChild); }
  if (pg.update && v.firstElementChild) pg.update(v.firstElementChild);
  if (!S.me && users().length && S.mode !== 'sample' && !S.askedMe && cur !== 'setup') { S.askedMe = true; pickMe(); }
}
function refresh() { if (!S.ready) return; checkRealArrived(); if (PAGES[cur] && PAGES[cur].update) render(false); }
window.addEventListener('hashchange', route);
document.addEventListener('visibilitychange', () => { if (!document.hidden && eng && eng.today !== today()) changed(); });
async function pickMe() {
  const btns = users().map(u => `<button type="button" class="pick-me" data-name="${esc(u)}" style="margin:6px 6px 0 0">${esc(u)}</button>`).join('');
  const d = $('#dlg');
  const p = ask('Which one are you?', 'New spending is marked as yours, and Which card starts with your cards. You can change this in Setup.', 'Later', `<div>${btns}</div>`);
  for (const b of $$('.pick-me', d)) b.onclick = () => { d.close('cancel'); Store.me(b.dataset.name); };
  await p;
}
document.addEventListener('click', e => {
  if (e.target.closest('nav.tabs a[data-tab=add]')) S.editTxn = null;
  const a = e.target.closest('[data-act]');
  if (!a) return;
  const act = a.dataset.act;
  if (act === 'start') leaveSample();
  if (act === 'go-setup') location.hash = 'setup';
  if (act === 'edit-card') { S.editCard = a.dataset.id || null; location.hash = 'card'; }
  if (act === 'edit-txn') { S.editTxn = data().tx[a.dataset.id] ? Object.assign({}, data().tx[a.dataset.id]) : null; location.hash = 'add'; }
});

// ------------------------------------------------------------ Home
PAGES.home = {
  view: () => '<div id="h"></div>',
  update(v) {
    const mb = E.monthBudget(eng), t = mb.total, alerts = E.collectAlerts(eng, feeList());
    const cards = eng.activeCards(), left = mb.days_in_month - mb.days_elapsed;
    const pct = t.budget > 0 ? Math.min(t.spent / t.budget, 1) * 100 : 0, proj = t.budget > 0 ? Math.min(t.projected / t.budget, 1) * 100 : 0;
    const cls = t.status === 'over' ? 'bad' : t.status === 'trending_over' || t.status === 'warn' ? 'warn' : '';
    const pace = t.budget > 0 ? (t.status === 'over' ? `<span class="st-bad">Over budget by ${M(t.spent - t.budget, 0)}</span>`
      : `On pace for ${M(t.projected, 0)}${left > 0 ? ` · ${M(mb.safe_daily_spend, 0)} a day keeps you on budget for the last ${plural(left, 'day')}` : ''}`) : '<a href="#setup">Set a monthly budget</a>';
    const tiles = cards.map(c => {
      const ths = E.cardThresholds(eng, c.id).filter(th => th.kind !== 'welcome' || th.status === 'unmet').slice(0, 2);
      const mts = ths.map(th => { const [txt, k] = thStatus(th); return `<div class="mt"><div class="spread"><span>${esc(th.label.replace(/^Cap \((bonus spend|bonus cashback)\): /, 'Bonus cap: '))}</span><span class="num">${esc(txt)}</span></div>${meter(th.used, th.limit, th.pending, k === 'ok' ? '' : k)}</div>`; }).join('');
      const terms = eng.termsFor(c);
      return `<a class="ccard" href="#cards" data-card="${esc(c.id)}" style="${tone(c)}"><div class="nm"><span>${esc(c.nickname)}</span><span class="num">${c.last4 ? '•••• ' + esc(c.last4) : ''}</span></div>${ths.length ? '' : '<div class="chip"></div>'}${mts || `<div class="mt">${esc(terms.name)} · ${esc(terms.rateLabel(terms.base_rate))} base</div>`}<div class="ft"><span>${esc(c.holder || 'Joint')}</span><span>${esc(terms.name)}</span></div></a>`;
    }).join('') + '<a class="ccard add" href="#card" data-act="edit-card">+ Add a card</a>';
    const LV = { urgent: 'Urgent', warning: 'Soon', info: 'FYI' };
    const go = { af: 'fees', payment: 'fees', min: 'cards', cap: 'cards', custom: 'cards', posting: 'cards', budget: 'spending', terms: 'terms', review: 'review' };
    const al = alerts.slice(0, S.allAlerts ? 99 : 6).map(a => `<li class="alert"><span class="lvl ${a.level}">${LV[a.level]}</span><div><a href="#${go[a.kind] || 'home'}" style="color:var(--ink)"><b>${esc(a.title)}</b></a><p>${esc(a.detail)}</p></div></li>`).join('');
    v.querySelector('#h').innerHTML = `
      <section class="hero"><div class="spread"><span class="muted">${esc(D(E.dn(mb.month + '-01'), '%b %Y'))} spending</span><a href="#spending" class="small">Details</a></div>
        <div class="big">${esc(M(t.spent, 0))} ${t.budget > 0 ? `<span class="of">of ${esc(M(t.budget, 0))}</span>` : ''}</div>
        ${t.budget > 0 ? `<div class="meter lg"><i class="${cls}" style="width:${pct.toFixed(1)}%"></i>${proj > pct + 1 ? `<span class="tick" style="left:calc(${proj.toFixed(1)}% - 1px)" title="Projected"></span>` : ''}</div>` : ''}
        <p class="muted small">${pace}</p></section>
      <h2>Your cards <span class="muted tiny">${cards.length ? 'this window' : ''}</span></h2>
      <div class="wallet">${tiles}</div>
      <div class="row"><a class="btn pri" href="#which" style="flex:1">Which card should I use?</a><a class="btn" href="#add" style="flex:1">Log spending</a></div>
      <h2>Needs attention <span class="muted tiny">${alerts.length || ''}</span></h2>
      ${alerts.length ? `<ul class="plain panel">${al}</ul>${alerts.length > 6 && !S.allAlerts ? '<button class="ghost sm" id="all-al" style="margin-top:8px">Show all</button>' : ''}` : '<p class="muted">Nothing needs you right now.</p>'}`;
    const all = v.querySelector('#all-al'); if (all) all.onclick = () => { S.allAlerts = true; render(); };
    for (const a of $$('.ccard[data-card]', v)) a.onclick = () => { S.focusCard = a.dataset.card; };
  },
};

// ------------------------------------------------------------ Which card
function mccChips(merchant, selected) {
  const cands = E.mccLookup(merchant, mapList());
  return [cands, cands.map(c => `<button type="button" class="cand" data-mcc="${esc(c.mcc)}" aria-pressed="${c.mcc === selected}">${esc(c.mcc)} · ${esc(c.description)}<small>${esc(c.confidence)} · ${esc(c.source)}${c.note ? ' · ' + esc(c.note) : ''}</small></button>`).join('')];
}
const chanOpts = sel => Object.entries(E.CHANNELS).map(([k, l]) => `<option value="${k}" ${k === sel ? 'selected' : ''}>${esc(l)}</option>`).join('');
PAGES.which = {
  view: () => {
    const w = S.which, who = users();
    return `<h1 style="margin-top:20px">Which card?</h1>
    <p class="muted">Type the shop and amount. Cards are ranked by what they earn after fees, using each card's caps, minimums and posting dates.</p>
    <div class="panel" style="margin-top:14px">
      <label class="f"><span>Merchant</span><input id="w-merchant" autocomplete="off" placeholder="e.g. Shopee, Din Tai Fung" value="${esc(w.merchant || '')}"></label>
      <div class="cands" id="w-cands"></div>
      <div class="row" style="margin-top:10px"><button type="button" class="sm" id="w-ask" hidden>Ask Claude for the MCC</button><span id="w-ai-s" class="muted tiny"></span></div>
      <div id="w-ai"></div>
      <div class="grid2">
        <label class="f"><span>Amount (S$)</span><input id="w-amount" inputmode="decimal" placeholder="0.00" value="${esc(w.amount || '')}"></label>
        <label class="f"><span>MCC</span><input id="w-mcc" inputmode="numeric" maxlength="4" placeholder="4 digits" value="${esc(w.mcc || '')}"></label>
        <label class="f"><span>Date</span><input id="w-date" type="date" value="${esc(w.date || E.iso(today()))}"></label>
        <label class="f"><span>Whose cards</span><select id="w-for"><option value="Anyone">Anyone's</option>${who.map(u => `<option ${u === (w.for || S.me) ? 'selected' : ''}>${esc(u)}</option>`).join('')}</select></label>
      </div>
      <label class="f"><span>How you'll pay</span><select id="w-channel">${chanOpts(w.channel || 'in_person')}</select></label>
      <label class="ck"><input type="checkbox" id="w-fx" ${w.fx ? 'checked' : ''}> Charged in a foreign currency</label>
      <p class="muted tiny" id="w-desc"></p>
    </div>
    <div id="w-res"></div>`;
  },
  bind(v) {
    const w = S.which;
    const read = () => Object.assign(w, { merchant: $('#w-merchant').value, amount: $('#w-amount').value, mcc: $('#w-mcc').value.trim(), date: $('#w-date').value,
      for: $('#w-for').value, channel: $('#w-channel').value, fx: $('#w-fx').checked });
    let t = null;
    v.addEventListener('input', e => {
      if (e.target.id === 'w-mcc') w.mccManual = !!e.target.value.trim();
      if (e.target.id === 'w-merchant') { w.ai = null; if (!w.mccManual) $('#w-mcc').value = ''; }
      read(); clearTimeout(t); t = setTimeout(() => { if (v.isConnected) PAGES.which.update(v); }, 120);
    });
    v.addEventListener('change', () => { read(); PAGES.which.update(v); });
    v.addEventListener('click', e => {
      const c = e.target.closest('.cand');
      if (c) { $('#w-mcc').value = c.dataset.mcc; w.mccManual = true; read(); PAGES.which.update(v); }
      const lg = e.target.closest('[data-log]');
      if (lg) {
        const amt = toNum(w.amount);
        S.editTxn = shape(TXN, { txn_date: w.date || E.iso(today()), amount: amt || 0, merchant: w.merchant.trim(), card_id: lg.dataset.log, mcc: w.mcc,
          channel: w.channel, foreign_currency: w.fx, spent_by: eng.cardById[lg.dataset.log]?.holder || S.me });
        S.editTxn._fromWhich = true; location.hash = 'add';
      }
      const sv = e.target.closest('[data-save-map]');
      if (sv) saveMapping(w.merchant, sv.dataset.saveMap, sv.dataset.src, sv.dataset.note || '').then(() => PAGES.which.update(v));
    });
    const askBtn = $('#w-ask');
    askBtn.hidden = !caps.sample;
    askBtn.onclick = () => askClaude(v);
  },
  update(v) {
    const w = S.which, merchant = (w.merchant || '').trim();
    const [cands, chips] = mccChips(merchant, w.mcc);
    if (!w.mccManual && cands.length && !$('#w-mcc').value) { $('#w-mcc').value = cands[0].mcc; w.mcc = cands[0].mcc; }
    $('#w-cands').innerHTML = merchant ? (chips || '<span class="muted tiny">No match in the built-in list. Enter the MCC if you know it, or ask Claude.</span>') : '';
    for (const b of $$('.cand', v)) b.setAttribute('aria-pressed', b.dataset.mcc === w.mcc);
    const ai = w.ai;
    $('#w-ai').innerHTML = ai ? `<div class="panel" style="margin-top:10px;background:var(--panel2)"><div class="spread"><b>Claude: ${esc(ai.mcc)} · ${esc(E.mccDescription(ai.mcc))}</b><span class="pill st-info">${esc(ai.confidence)}</span></div>
      <p class="small">${esc(ai.reason)}</p>${ai.alternates.length ? `<p class="tiny muted">Also possible: ${ai.alternates.map(a => `${esc(a.mcc)} (${esc(a.why)})`).join('; ')}</p>` : ''}
      <p class="tiny muted">Claude can't browse here, so this is an informed guess. Check the MCC on your statement or bank app after you buy.</p>
      <div class="row"><button class="sm cand" data-mcc="${esc(ai.mcc)}" type="button">Use ${esc(ai.mcc)}</button><button class="sm ghost" type="button" data-save-map="${esc(ai.mcc)}" data-src="ai" data-note="${esc(ai.reason.slice(0, 140))}">Remember for this merchant</button></div></div>` : '';
    let mcc = '';
    try { mcc = E.normaliseMcc(w.mcc || ''); } catch (e) { mcc = ''; }
    $('#w-desc').textContent = mcc ? `MCC ${mcc}: ${E.mccDescription(mcc)} · budget category ${E.categoryForMcc(mcc)}` : (w.mcc ? 'MCC must be 4 digits.' : '');
    const amount = toNum(w.amount);
    const res = $('#w-res');
    if (!eng.activeCards().length) { res.innerHTML = '<p class="empty">Add your cards to compare them. <a href="#card" data-act="edit-card">Add a card</a></p>'; return; }
    if (!amount || amount <= 0) { res.innerHTML = '<p class="empty">Enter an amount to rank your cards.</p>'; return; }
    const evs = eng.advise({ amount, merchant, mcc, channel: w.channel || 'in_person', foreign_currency: !!w.fx }, E.dn(w.date || E.iso(today())), w.for === 'Anyone' ? null : w.for);
    if (!evs.length) { res.innerHTML = `<p class="empty">No active cards for ${esc(w.for)}.</p>`; return; }
    res.innerHTML = `<h2>Best to worst</h2>` + evs.map((e, i) => {
      const net = e.fx_fee ? `<span class="muted small">worth ${esc(M(e.value))}, minus the ${esc(M(e.fx_fee))} FX fee: ${esc(M(e.net_value))} net</span>` : `<span class="muted small">worth about ${esc(M(e.value))}</span>`;
      const potential = e.status === 'bonus_min_unmet' && e.potential_reward > e.reward ? `<li class="i">Earns ${esc(rewardText(e.terms, e.potential_reward))} if you reach the minimum this window.</li>` : '';
      return `<article class="res ${i === 0 ? 'best' : ''}"><div class="res-h"><span class="sw" style="${tone(e.card)}"></span><div><span class="rank">${i === 0 ? 'Best choice' : '#' + (i + 1)}</span><b style="display:block">${esc(eng.cardLabel(e.card.id))}</b><small>${esc(e.terms.name)}${e.rule ? ' · ' + esc(e.rule.label) : ''}</small></div><span class="pill ${STATUS_CLS[e.status]}">${STATUS_TXT[e.status]}</span></div>
        <div class="res-n"><span class="v">${esc(rewardText(e.terms, e.reward))}</span>${net}</div>
        <p class="muted tiny">Posts about ${esc(D(e.posting.typical, '%a %d %b'))}${e.posting.late !== e.posting.typical ? ` (as late as ${esc(D(e.posting.late, '%a %d %b'))})` : ''} · counts in ${esc(e.window.label)}</p>
        <ul class="notes">${e.good.map(g => `<li class="g">${esc(g)}</li>`).join('')}${e.warnings.map(g => `<li class="w">${esc(g)}</li>`).join('')}${e.info.map(g => `<li class="i">${esc(g)}</li>`).join('')}${potential}</ul>
        <div class="row" style="margin-top:10px"><button class="sm" type="button" data-log="${esc(e.card.id)}">Log on this card</button></div></article>`;
    }).join('');
  },
};
async function askClaude(v) {
  const w = S.which, merchant = (w.merchant || '').trim(), st = $('#w-ai-s'), btn = $('#w-ask');
  if (!merchant) { toast('Type the merchant name first.'); return; }
  const local = E.mccLookup(merchant, mapList()).map(c => `${c.mcc} ${c.description} (${c.confidence}, ${c.source})`).join('; ') || 'none';
  const prompt = `You help a household in Singapore choose which credit card to use. Card rewards depend on the Merchant Category Code (MCC) the shop's card terminal sends.

Merchant as the person typed it: "${merchant.slice(0, 120)}"
How they will pay: ${E.CHANNELS[w.channel] || 'in person'}${w.fx ? ', charged in a foreign currency' : ''}
Candidates from a built-in lookup table (can be wrong): ${local}

Which MCC will this merchant most likely charge under in Singapore? Think about what the business actually is, how it usually takes card payments (e.g. a marketplace, a payment aggregator, a hotel brand code), and well-known exceptions.
Reply with only a JSON object, no other text:
{"mcc":"4 digits","confidence":"high|medium|low","reason":"one or two plain sentences","alternates":[{"mcc":"4 digits","why":"few words"}]}
If you don't recognise the merchant, give your best guess from the name with confidence "low" and say so in reason.`;
  btn.disabled = true; st.textContent = 'Asking Claude…';
  try {
    const r = await caps.sample(prompt, { modelTier: 'default' });
    const m = String(r.text || '').match(/\{[\s\S]*\}/);
    const j = m ? JSON.parse(m[0]) : null;
    const mcc = j && /^\d{4}$/.test(String(j.mcc)) ? String(j.mcc) : null;
    if (!mcc) throw { code: 'bad_answer' };
    w.ai = { mcc, confidence: ['high', 'medium', 'low'].includes(j.confidence) ? j.confidence : 'low', reason: String(j.reason || '').slice(0, 400),
      alternates: (Array.isArray(j.alternates) ? j.alternates : []).filter(a => a && /^\d{4}$/.test(String(a.mcc))).slice(0, 3).map(a => ({ mcc: String(a.mcc), why: String(a.why || '').slice(0, 80) })) };
    st.textContent = '';
    PAGES.which.update(v);
  } catch (e) {
    console.warn('Ask Claude failed', e);
    if (e && e.code === 'not_granted') { btn.hidden = true; st.textContent = ''; }
    else st.textContent = e && e.code === 'rate_limited' ? 'Claude is busy. Try again in a minute.' : 'Claude could not answer that. Try again or enter the MCC yourself.';
  } finally { btn.disabled = false; }
}
async function saveMapping(merchant, mcc, source, notes) {
  const key = E.normaliseMerchant(merchant);
  if (!key || !/^\d{4}$/.test(mcc)) return;
  const existing = mapList().find(m => m.merchant_key === key);
  const rec = shape(MAP, Object.assign({}, existing || { id: newId(), created_at: stamp() }, { merchant_key: key, merchant_display: merchant.trim(), mcc, source, notes }));
  await Store.put('maps', rec);
  toast(`Saved: ${merchant.trim()} uses MCC ${mcc}.`);
}

// ------------------------------------------------------------ Add / edit spending
PAGES.add = {
  view() {
    const t = S.editTxn || shape(TXN, { txn_date: E.iso(today()), spent_by: S.me, channel: 'in_person' });
    S.form = t;
    const editing = !!(t.id && data().tx[t.id]);
    const cards = eng.wallet.filter(c => c.active || c.id === t.card_id);
    const cats = E.categoryNames();
    return `<h1 style="margin-top:20px">${editing ? 'Edit spending' : 'Log spending'}</h1>
    <form id="tf" class="panel" style="margin-top:14px" novalidate>
      <div class="grid2">
        <label class="f"><span>Amount (S$)</span><input id="t-amount" inputmode="decimal" required placeholder="0.00" value="${t.amount ? esc(t.amount) : ''}"></label>
        <label class="f"><span>Date</span><input id="t-date" type="date" required value="${esc(t.txn_date)}"></label>
      </div>
      <label class="f"><span>Merchant</span><input id="t-merchant" autocomplete="off" value="${esc(t.merchant)}" placeholder="Where you bought it"></label>
      <div class="cands" id="t-cands"></div>
      <div class="grid2">
        <label class="f"><span>MCC</span><input id="t-mcc" inputmode="numeric" maxlength="4" value="${esc(t.mcc)}" placeholder="4 digits"></label>
        <label class="f"><span>Category</span><select id="t-cat"><option value="">Auto</option>${cats.map(c => `<option ${c === t.category ? 'selected' : ''}>${esc(c)}</option>`).join('')}</select></label>
      </div>
      <label class="f"><span>Card</span><select id="t-card"><option value="">Cash / other (not on a card)</option>${cards.map(c => `<option value="${esc(c.id)}" ${c.id === t.card_id ? 'selected' : ''}>${esc(eng.cardLabel(c.id))}</option>`).join('')}</select></label>
      <label class="f"><span>How you paid</span><select id="t-channel">${chanOpts(t.channel)}</select></label>
      <label class="ck"><input type="checkbox" id="t-fx" ${t.foreign_currency ? 'checked' : ''}> Charged in a foreign currency</label>
      <div class="grid2" id="t-fxd" ${t.foreign_currency ? '' : 'hidden'}>
        <label class="f"><span>Currency</span><input id="t-ocur" maxlength="3" value="${esc(t.original_currency)}" placeholder="JPY"></label>
        <label class="f"><span>Amount in that currency</span><input id="t-oamt" inputmode="decimal" value="${t.original_amount ?? ''}"></label>
      </div>
      <div class="grid2">
        <label class="f"><span>Spent by</span><select id="t-by">${users().map(u => `<option ${u === t.spent_by ? 'selected' : ''}>${esc(u)}</option>`).join('')}<option value="" ${t.spent_by ? '' : 'selected'}>Unassigned</option></select></label>
        <label class="f"><span>Status</span><select id="t-status"><option value="pending">Pending</option><option value="posted" ${t.status === 'posted' ? 'selected' : ''}>Posted</option></select></label>
      </div>
      <label class="f" id="t-pd" ${t.status === 'posted' ? '' : 'hidden'}><span>Posted on (from your statement or app)</span><input id="t-posted" type="date" value="${esc(t.posted_date || '')}"></label>
      <label class="ck"><input type="checkbox" id="t-conf" ${t.mcc_confirmed ? 'checked' : ''}> MCC checked on the statement (remembers it for this merchant)</label>
      <label class="ck"><input type="checkbox" id="t-excl" ${t.exclude_from_budget ? 'checked' : ''}> Leave out of the budget</label>
      <label class="f"><span>Notes</span><input id="t-notes" value="${esc(t.notes)}"></label>
      <div id="t-hint" class="small" style="margin-top:14px"></div>
      <div class="actions"><button class="pri" type="submit">${editing ? 'Save changes' : 'Save'}</button><button type="button" id="t-cancel">Cancel</button>${editing ? '<button type="button" class="danger" id="t-del">Delete</button>' : ''}</div>
    </form>`;
  },
  bind(v) {
    const f = $('#tf');
    let mccManual = !!S.form.mcc, t = null;
    f.addEventListener('input', e => {
      if (e.target.id === 't-mcc') mccManual = !!e.target.value.trim();
      if (e.target.id === 't-merchant' && !mccManual) $('#t-mcc').value = '';
      clearTimeout(t); t = setTimeout(() => { if (v.isConnected) this.hint(v, mccManual); }, 120);
    });
    f.addEventListener('change', e => {
      if (e.target.id === 't-fx') $('#t-fxd').hidden = !e.target.checked;
      if (e.target.id === 't-status') { $('#t-pd').hidden = e.target.value !== 'posted'; if (e.target.value === 'posted' && !$('#t-posted').value) $('#t-posted').value = E.iso(today()); }
      this.hint(v, mccManual);
    });
    f.addEventListener('click', e => { const c = e.target.closest('.cand'); if (c) { $('#t-mcc').value = c.dataset.mcc; mccManual = true; this.hint(v, mccManual); } });
    $('#t-cancel').onclick = () => { const back = S.form._fromWhich ? 'which' : 'spending'; S.editTxn = null; location.hash = back; };
    const del = $('#t-del');
    if (del) del.onclick = async () => {
      if (!(await ask('Delete this spending?', `${S.form.merchant || 'This entry'} · ${M(S.form.amount)} on ${D(S.form.txn_date)}`, 'Delete'))) return;
      await Store.put('tx', Object.assign({}, S.form, { deleted: true }), String(S.form.txn_date).slice(0, 7));
      S.editTxn = null; toast('Deleted.'); location.hash = 'spending';
    };
    f.addEventListener('submit', e => { e.preventDefault(); this.save(); });
    this.hint(v, mccManual);
  },
  read() {
    return Object.assign(shape(TXN, S.form), {
      txn_date: $('#t-date').value, amount: toNum($('#t-amount').value), merchant: $('#t-merchant').value.trim(), mcc: $('#t-mcc').value.trim(),
      category: $('#t-cat').value, card_id: $('#t-card').value, channel: $('#t-channel').value, foreign_currency: $('#t-fx').checked,
      original_currency: $('#t-fx').checked ? $('#t-ocur').value.trim().toUpperCase() : '', original_amount: $('#t-fx').checked ? toNum($('#t-oamt').value) : null,
      spent_by: $('#t-by').value, status: $('#t-status').value, posted_date: $('#t-status').value === 'posted' ? ($('#t-posted').value || null) : null,
      mcc_confirmed: $('#t-conf').checked, exclude_from_budget: $('#t-excl').checked, notes: $('#t-notes').value.trim() });
  },
  hint(v, mccManual) {
    const r = this.read();
    const [cands, chips] = mccChips(r.merchant, r.mcc);
    if (!mccManual && cands.length && !r.mcc) { $('#t-mcc').value = cands[0].mcc; r.mcc = cands[0].mcc; }
    $('#t-cands').innerHTML = r.merchant ? chips : '';
    for (const b of $$('.cand', v)) b.setAttribute('aria-pressed', b.dataset.mcc === r.mcc);
    const box = $('#t-hint'), isEdit = !!data().tx[r.id];
    let mcc = '';
    try { mcc = E.normaliseMcc(r.mcc); } catch (e) { box.innerHTML = '<span class="st-warn">MCC must be up to 4 digits.</span>'; return; }
    const lines = [];
    if (mcc) lines.push(`<span class="muted">MCC ${esc(mcc)}: ${esc(E.mccDescription(mcc))} · category ${esc(r.category || E.categoryForMcc(mcc))}</span>`);
    if (r.amount > 0 && r.txn_date) {
      const p = { amount: r.amount, merchant: r.merchant, mcc, channel: r.channel, foreign_currency: r.foreign_currency };
      const d = E.dn(r.txn_date);
      if (r.card_id && eng.ledgers[r.card_id] && !isEdit) {
        const e = eng.ledgers[r.card_id].evaluate(p, d);
        lines.push(`<b>${esc(rewardText(e.terms, e.reward))}</b> on this card · ${STATUS_TXT[e.status]} · counts in ${esc(e.window.label)}`);
        for (const w of e.warnings) lines.push(`<span class="st-warn">! ${esc(w)}</span>`);
      }
      const best = eng.advise(p, d, null)[0];
      if (best && best.card.id !== r.card_id && !isEdit) lines.push(`<span class="muted">Best card for this: ${esc(eng.cardLabel(best.card.id))} (${esc(rewardText(best.terms, best.reward))})</span>`);
    }
    if (r.card_id && isEdit) { const res = eng.resultByTxn[r.id]; if (res) lines.push(`<span class="muted">Earned ${esc(rewardText(eng.ledgers[r.card_id].terms, res.reward))} · ${STATUS_TXT[res.status] || ''}${res.note ? ' · ' + esc(res.note) : ''}</span>`); }
    box.innerHTML = lines.join('<br>');
  },
  async save() {
    const r = this.read();
    if (!r.txn_date) { toast('Pick the date.'); return; }
    if (!r.amount) { toast('Enter the amount (negative for a refund).'); return; }
    try { r.mcc = E.normaliseMcc(r.mcc); } catch (e) { toast('MCC must be up to 4 digits.'); return; }
    if (r.status === 'posted' && r.posted_date && r.posted_date < r.txn_date) { toast('The posted date can\'t be before the purchase date.'); return; }
    const prev = data().tx[r.id];
    if (!r.id) { r.id = newId(); r.created_at = stamp(); }
    delete r._fromWhich;
    await Store.put('tx', r, prev ? String(prev.txn_date).slice(0, 7) : null);
    if (r.mcc_confirmed && r.merchant && r.mcc) {
      const key = E.normaliseMerchant(r.merchant), m = mapList().find(x => x.merchant_key === key);
      if (!m || m.mcc !== r.mcc || m.source !== 'confirmed') await saveMapping(r.merchant, r.mcc, 'confirmed', '');
    }
    const back = S.form._fromWhich ? 'which' : 'spending';
    S.editTxn = null; S.month = String(r.txn_date).slice(0, 7);
    toast(prev ? 'Saved.' : `Logged ${M(r.amount)} at ${r.merchant || 'a merchant'}.`);
    location.hash = back;
  },
};

// ------------------------------------------------------------ Spending (budget + statement)
const monthAdd = (m, k) => { const [y, mm] = m.split('-').map(Number), i = y * 12 + mm - 1 + k; return `${Math.floor(i / 12)}-${String(i % 12 + 1).padStart(2, '0')}`; };
PAGES.spending = {
  view: () => '<div id="sp"></div>',
  update(v) {
    const thisMonth = E.fmt(today(), '%Y-%m');
    const m = S.month || thisMonth, mb = E.monthBudget(eng, m), t = mb.total;
    const f = S.txFilter || (S.txFilter = { q: '', who: '', st: '' });
    const line = l => {
      const k = l.status === 'over' ? 'bad' : l.status === 'trending_over' || l.status === 'warn' ? 'warn' : '';
      const txt = l.budget <= 0 ? '' : l.status === 'over' ? `<span class="st-bad">Over by ${esc(M(l.spent - l.budget, 0))}</span>` : l.status === 'trending_over' ? `<span class="st-warn">On pace for ${esc(M(l.projected, 0))}</span>` : `${esc(M(l.remaining, 0))} left`;
      return `<div class="bl"><div class="spread"><span>${esc(l.name)}</span><span class="num">${esc(M(l.spent, 0))}${l.budget > 0 ? ` <span class="muted">/ ${esc(M(l.budget, 0))}</span>` : ''}</span></div>${l.budget > 0 ? meter(l.spent, l.budget, 0, k) : ''}<div class="tiny muted" style="text-align:right">${txt}</div></div>`;
    };
    const hist = E.monthlyHistory(eng, 12).map(([mm, s, b]) => [mm, s, b]);
    const top = Math.max(1, ...hist.map(h => Math.max(h[1], h[2]))) * 1.08;
    const cols = hist.map(([mm, s, b]) => {
      const within = Math.min(s, b > 0 ? b : s), over = b > 0 ? Math.max(s - b, 0) : 0;
      return `<button type="button" class="col" data-m="${mm}" aria-pressed="${mm === m}" aria-label="${esc(D(E.dn(mm + '-01'), '%b %Y'))}: ${esc(M(s, 0))} spent">
        ${over > 0 ? `<i class="ov" style="height:${(over / top * 100).toFixed(1)}%"></i>` : ''}<i class="${over > 0 ? '' : 'top'}" style="height:${(within / top * 100).toFixed(1)}%"></i>
        ${b > 0 ? `<span class="bud" style="bottom:${(b / top * 100).toFixed(1)}%"></span>` : ''}</button>`;
    }).join('');
    const xl = hist.map(([mm]) => `<span><span class="l">${esc(D(E.dn(mm + '-01'), '%b'))}</span><span class="s">${esc(D(E.dn(mm + '-01'), '%b').slice(0, 1))}</span></span>`).join('');
    const rows = Object.values(data().tx).filter(x => String(x.txn_date).startsWith(m))
      .filter(x => !f.q || (x.merchant + ' ' + x.notes).toLowerCase().includes(f.q.toLowerCase()))
      .filter(x => !f.who || x.spent_by === f.who).filter(x => !f.st || x.status === f.st)
      .sort((a, b) => (a.txn_date < b.txn_date ? 1 : a.txn_date > b.txn_date ? -1 : (a.created_at < b.created_at ? 1 : -1)));
    let lastDay = '', list = '';
    for (const x of rows) {
      if (x.txn_date !== lastDay) { lastDay = x.txn_date; list += `<div class="day">${esc(D(x.txn_date, '%a %d %b'))}</div>`; }
      const r = eng.resultByTxn[x.id], terms = x.card_id && eng.ledgers[x.card_id] ? eng.ledgers[x.card_id].terms : null;
      const cat = x.category || E.categoryForMcc(x.mcc);
      list += `<div class="tx ${x.amount < 0 ? 'neg' : ''}" data-act="edit-txn" data-id="${esc(x.id)}" role="button" tabindex="0">
        <span class="m">${esc(x.merchant || 'Unnamed')}</span><span class="a">${esc(M(x.amount))}</span>
        <span class="d">${esc(eng.cardLabel(x.card_id))} · ${esc(cat)}${x.spent_by ? ' · ' + esc(x.spent_by) : ''}${x.status === 'pending' ? ' · <span class="st-warn">pending</span>' : ''}${x.exclude_from_budget ? ' · not in budget' : ''}</span>
        <span class="r">${r && terms ? esc(rewardText(terms, r.reward)) + (r.note ? ' ·' : '') : ''}${r && r.note ? ` <span class="st-warn" title="${esc(r.note)}">!</span>` : ''}</span></div>`;
    }
    const people = Object.entries(mb.by_person).sort((a, b) => b[1] - a[1]);
    const byCard = Object.entries(mb.by_card).sort((a, b) => b[1] - a[1]);
    const pend = Object.values(data().tx).filter(x => x.status === 'pending' && x.card_id && E.dn(x.txn_date) <= today() - 2);
    v.querySelector('#sp').innerHTML = `
      <div class="spread" style="margin-top:20px"><button class="sm" id="m-prev" aria-label="Previous month">‹</button><h1 style="font-size:28px">${esc(D(E.dn(m + '-01'), '%b %Y'))}</h1><button class="sm" id="m-next" aria-label="Next month" ${m >= thisMonth ? 'disabled' : ''}>›</button></div>
      <section class="panel" style="margin-top:14px">${line(Object.assign({}, t, { name: 'All spending' }))}
        ${m === thisMonth && t.budget > 0 && mb.days_in_month > mb.days_elapsed ? `<p class="tiny muted">${esc(M(mb.safe_daily_spend, 0))} a day for the last ${plural(mb.days_in_month - mb.days_elapsed, 'day')} keeps you on budget.</p>` : ''}</section>
      <h2>By category</h2><section class="panel">${mb.categories.filter(l => l.spent || l.budget).map(line).join('') || '<p class="muted">No spending this month.</p>'}</section>
      <h2>Last 12 months</h2>
      <section class="panel"><div class="chart" id="chart">${cols}</div><div class="xl">${xl}</div>
        <div class="key"><span><i style="background:var(--rose)"></i>Within budget</span><span><i style="background:var(--bad)"></i>Over budget</span><span><i style="background:var(--ink);height:2px;vertical-align:3px"></i>Budget</span></div>
        <p class="readout" id="readout"></p>
        <details><summary class="small muted">Table</summary><div class="scroll"><table><thead><tr><th>Month</th><th class="n">Spent</th><th class="n">Budget</th></tr></thead><tbody>${hist.map(([mm, s, b]) => `<tr><td>${esc(D(E.dn(mm + '-01'), '%b %Y'))}</td><td class="n">${esc(M(s, 0))}</td><td class="n">${b ? esc(M(b, 0)) : '–'}</td></tr>`).join('')}</tbody></table></div></details></section>
      ${people.length ? `<h2>Who spent it</h2><section class="panel">${people.map(([k, s]) => `<div class="spread bl"><span>${esc(k)}</span><span class="num">${esc(M(s, 0))}</span></div>`).join('')}</section>` : ''}
      ${byCard.length ? `<h2>By card</h2><section class="panel">${byCard.map(([k, s]) => `<div class="spread bl"><span>${esc(k)}</span><span class="num">${esc(M(s, 0))}</span></div>`).join('')}</section>` : ''}
      <h2>Transactions <span class="muted tiny">${rows.length}</span></h2>
      ${pend.length ? `<div class="banner" style="margin-bottom:10px"><p class="small">${plural(pend.length, 'pending charge')} older than 2 days. Mark them posted with the date from your bank app so posting estimates learn your banks' timing.</p></div>` : ''}
      <div class="row"><input id="f-q" placeholder="Search merchant or note" value="${esc(f.q)}" style="flex:1 1 180px">
        <select id="f-who" style="flex:0 1 140px"><option value="">Everyone</option>${users().map(u => `<option ${u === f.who ? 'selected' : ''}>${esc(u)}</option>`).join('')}</select>
        <select id="f-st" style="flex:0 1 130px"><option value="">Any status</option><option value="pending" ${f.st === 'pending' ? 'selected' : ''}>Pending</option><option value="posted" ${f.st === 'posted' ? 'selected' : ''}>Posted</option></select></div>
      <div>${list || '<p class="empty">No transactions here yet. Tap + to log one.</p>'}</div>`;
    $('#m-prev').onclick = () => { S.month = monthAdd(m, -1); PAGES.spending.update(v); };
    $('#m-next').onclick = () => { S.month = monthAdd(m, 1); PAGES.spending.update(v); };
    const fq = $('#f-q');
    fq.oninput = () => { f.q = fq.value; clearTimeout(fq.t); fq.t = setTimeout(() => { if (!v.isConnected) return; PAGES.spending.update(v); const n = $('#f-q'); n.focus(); n.setSelectionRange(n.value.length, n.value.length); }, 250); };
    $('#f-who').onchange = e => { f.who = e.target.value; PAGES.spending.update(v); };
    $('#f-st').onchange = e => { f.st = e.target.value; PAGES.spending.update(v); };
    const ro = $('#readout');
    const show = mm => { const h = hist.find(x => x[0] === mm); if (h) ro.innerHTML = `<b>${esc(D(E.dn(mm + '-01'), '%b %Y'))}</b>: ${esc(M(h[1], 0))} spent${h[2] ? ` of ${esc(M(h[2], 0))} budget${h[1] > h[2] ? ` · <span class="st-bad">over by ${esc(M(h[1] - h[2], 0))}</span>` : ''}` : ''}`; };
    show(m);
    for (const c of $$('.col', v)) { c.onpointerenter = () => show(c.dataset.m); c.onfocus = () => show(c.dataset.m); c.onclick = () => { S.month = c.dataset.m; PAGES.spending.update(v); }; }
    $('#chart').onpointerleave = () => show(m);
    for (const r of $$('.tx', v)) r.onkeydown = e => { if (e.key === 'Enter') r.click(); };
  },
};

// ------------------------------------------------------------ Cards
function rulesHtml(terms, card) {
  const sel = new Set(card ? card.selected_categories || [] : []);
  const out = [`<li>Base: ${esc(terms.rateLabel(terms.base_rate))}${terms.base_block > 1 ? ` per S$${terms.base_block} block` : ''}${terms.fcy_base_rate !== null ? ` · foreign currency ${esc(terms.rateLabel(terms.fcy_base_rate))}` : ''}</li>`];
  for (const r of terms.bonuses) {
    if (r.requires_selection && card && !sel.has(r.requires_selection)) continue;
    const cap = r.cap ? ` · cap ${r.cap.unit === 'reward' ? esc(M(r.cap.amount, 0)) + ' cashback' : esc(M(r.cap.amount, 0)) + ' spend'} per ${esc(E.PERIOD_LABELS[r.cap.period].toLowerCase())}` : '';
    const min = r.min_spend ? ` · needs ${esc(M(r.min_spend.amount, 0))} a ${esc(E.PERIOD_LABELS[r.min_spend.period].toLowerCase())}` : '';
    out.push(`<li><b>${esc(r.label)}</b>: ${esc(terms.rateLabel(r.rate))}${cap}${min}${r.requires_selection ? ' · chosen category' : ''}</li>`);
  }
  if (terms.min_spend) out.push(`<li>Card minimum: ${esc(M(terms.min_spend.amount, 0))} a ${esc(E.PERIOD_LABELS[terms.min_spend.period].toLowerCase())}</li>`);
  if (terms.monthly_fee) out.push(`<li>${esc(E.monthlyFeeText(terms.monthly_fee))}</li>`);
  if (terms.card_type === 'debit') out.push('<li>Debit card: paid straight from your bank account, so no payment due date.</li>');
  out.push(`<li class="muted">Windows follow the ${terms.window_basis === 'posting_date' ? 'posting date' : 'transaction date'}${terms.window_grace_days ? ` (+${terms.window_grace_days} days grace)` : ''} · FX fee ${esc(String(terms.fcy_fee_pct))}% · ${terms.exclusions.size} excluded MCC ranges</li>`);
  return `<ul class="small" style="padding-left:18px;margin:8px 0">${out.join('')}</ul>`;
}
PAGES.cards = {
  tab: 'more',
  view: () => '<div id="cd"></div>',
  update(v) {
    const all = eng.wallet.slice().sort((a, b) => (b.active - a.active));
    const html = all.map(c => {
      const terms = eng.termsFor(c), led = eng.ledgers[c.id];
      const ths = c.active ? E.cardThresholds(eng, c.id) : [];
      const last = c.active ? E.lastWindowSummary(eng, c.id) : [];
      const lagL = eng.estimator.lag(c.id, 'in_person', false), lagO = eng.estimator.lag(c.id, 'online', false);
      const due = c.active ? E.paymentDues(eng).find(d => d.card.id === c.id) : null;
      const thHtml = ths.map(th => {
        const [txt, k] = thStatus(th);
        return `<div class="th"><div class="spread"><span class="small">${esc(th.label)}</span><span class="pill ${k === 'bad' ? 'st-bad' : k === 'warn' ? 'st-warn' : 'st-ok'}">${esc(txt)}</span></div>
          <div style="margin-top:8px">${meter(th.used, th.limit, th.pending, k === 'ok' ? '' : k)}</div>
          <div class="spread tiny muted" style="margin-top:4px"><span class="num">${esc(M(th.used, 0))} of ${esc(M(th.limit, 0))}</span><span>${esc(th.period.label)} · ${plural(th.daysLeft(eng.today), 'day')} left</span></div>
          ${th.pending > 0 ? `<p class="tiny muted">${esc(M(th.pending, 0))} still pending${th.at_risk > 0 ? `, <span class="st-warn">${esc(M(th.at_risk, 0))} may post after ${esc(D(th.period.end, '%d %b'))}</span>` : ''}</p>` : ''}
          ${th.note ? `<p class="tiny muted">${esc(th.note)}</p>` : ''}</div>`;
      }).join('');
      const lastHtml = last.length ? `<p class="tiny muted" style="margin-top:8px">Last window: ${last.map(th => `${esc(th.label.split(':')[0])} ${esc(M(th.used, 0))} / ${esc(M(th.limit, 0))} (${th.status === 'met' || th.status === 'full' ? 'reached' : th.status === 'unmet' ? 'missed' : 'not reached'})`).join(' · ')}</p>` : '';
      return `<article class="panel" id="card-${esc(c.id)}" style="margin-top:12px">
        <div class="res-h"><span class="sw" style="${tone(c)}"></span><div><b>${esc(eng.cardLabel(c.id))}</b><small>${esc(terms.name)}${c.active ? '' : ' · cancelled'}${terms.overridden ? ' · terms edited' : ''}</small></div><button class="sm" data-act="edit-card" data-id="${esc(c.id)}">Edit</button></div>
        ${thHtml || (c.active ? '<p class="tiny muted" style="margin-top:8px">No caps or minimums on this card.</p>' : '')}${lastHtml}
        <details style="margin-top:6px"><summary class="small">Rules, dates and posting</summary>
          ${rulesHtml(terms, c)}
          <dl class="kv"><dt>Statement</dt><dd>closes on day ${c.statement_day}</dd>
          ${due ? `<dt>Payment due</dt><dd>${esc(D(due.due_date, '%a %d %b'))} (statement ${esc(D(due.statement_date, '%d %b'))})</dd>` : ''}
          <dt>Annual fee</dt><dd>${c.annual_fee_date ? esc(D(c.annual_fee_date)) : 'date not set'}${(c.annual_fee_amount ?? terms.annual_fee) ? ' · ' + esc(M(c.annual_fee_amount ?? terms.annual_fee)) : ''}</dd>
          <dt>Posts in</dt><dd>${lagL.p50}–${lagL.p90} business days in person, ${lagO.p50}–${lagO.p90} online · ${esc(lagL.source)}</dd>
          ${c.credit_limit ? `<dt>Credit limit</dt><dd>${esc(M(c.credit_limit, 0))}</dd>` : ''}
          ${c.welcome_min_spend ? `<dt>Welcome offer</dt><dd>${esc(M(c.welcome_min_spend, 0))} by ${esc(D(c.welcome_deadline))} for ${esc(c.welcome_reward || 'the bonus')}</dd>` : ''}
          <dt>Rewards so far</dt><dd>${esc(rewardText(terms, led.totalReward(today() - 365, null)))} in the last 12 months</dd></dl>
          ${terms.notes ? `<p class="tiny muted">${esc(terms.notes)}</p>` : ''}</details></article>`;
    }).join('');
    v.querySelector('#cd').innerHTML = `<div class="spread" style="margin-top:20px"><h1>Cards</h1><button class="pri sm" data-act="edit-card">+ Add card</button></div>
      <p class="muted small">Bonus caps and minimums for the current window, including pending spend (striped).</p>${html || '<p class="empty">No cards yet.</p>'}`;
    if (S.focusCard) { const el = document.getElementById('card-' + S.focusCard); S.focusCard = null; if (el) setTimeout(() => el.scrollIntoView({ block: 'start' }), 30); }
  },
};
PAGES.card = {
  tab: 'more',
  view() {
    const c = S.editCard && data().wallet[S.editCard] ? Object.assign({}, data().wallet[S.editCard]) : shape(CARD, { holder: S.me });
    S.cform = c;
    const cat = Object.values(eng.catalog).sort((a, b) => (a.id === 'generic') - (b.id === 'generic') || a.name.localeCompare(b.name));
    const editing = !!c.id;
    return `<h1 style="margin-top:20px">${editing ? 'Edit card' : 'Add a card'}</h1>
    <form id="cf" class="panel" style="margin-top:14px" novalidate>
      <label class="f"><span>Card product</span><select id="c-cat">${cat.map(t => `<option value="${esc(t.id)}" ${t.id === c.catalog_id ? 'selected' : ''}>${esc(t.id === 'generic' ? 'Other card (base rate only)' : t.name)}</option>`).join('')}</select></label>
      <div id="c-rules"></div>
      <div class="grid2">
        <label class="f"><span>Nickname</span><input id="c-nick" value="${esc(c.nickname)}" placeholder="e.g. Citi Rewards"></label>
        <label class="f"><span>Last 4 digits</span><input id="c-last4" inputmode="numeric" maxlength="4" value="${esc(c.last4)}"></label>
        <label class="f"><span>Card holder</span><select id="c-holder">${users().map(u => `<option ${u === c.holder ? 'selected' : ''}>${esc(u)}</option>`).join('')}<option value="" ${c.holder ? '' : 'selected'}>Joint / either</option></select></label>
        <label class="f"><span>Statement closes on day</span><input id="c-sday" type="number" min="1" max="31" inputmode="numeric" value="${esc(c.statement_day)}"></label>
        <label class="f"><span>Next annual fee date</span><input id="c-afdate" type="date" value="${esc(c.annual_fee_date || '')}"></label>
        <label class="f"><span>Annual fee (S$, if not standard)</span><input id="c-afamt" inputmode="decimal" value="${c.annual_fee_amount ?? ''}"></label>
        <label class="f"><span>Approved on</span><input id="c-appr" type="date" value="${esc(c.approved_date || '')}"></label>
        <label class="f"><span>Payment due (days after statement)</span><input id="c-due" type="number" min="1" max="60" value="${c.payment_due_days ?? ''}" placeholder="bank default"></label>
        <label class="f"><span>Credit limit (S$)</span><input id="c-limit" inputmode="decimal" value="${c.credit_limit ?? ''}"></label>
      </div>
      <div id="c-sel"></div>
      <h3 style="margin-top:22px">Your own limits</h3>
      <div class="grid3">
        <label class="f"><span>Spend at least</span><input id="c-cmin" inputmode="decimal" value="${c.custom_min_spend ?? ''}"></label>
        <label class="f"><span>Spend at most</span><input id="c-cmax" inputmode="decimal" value="${c.custom_max_spend ?? ''}"></label>
        <label class="f"><span>Per</span><select id="c-cper">${E.PERIODS.map(p => `<option value="${p}" ${p === c.custom_period ? 'selected' : ''}>${esc(E.PERIOD_LABELS[p])}</option>`).join('')}</select></label>
      </div>
      <h3 style="margin-top:22px">Welcome offer</h3>
      <div class="grid3">
        <label class="f"><span>Spend (S$)</span><input id="c-wmin" inputmode="decimal" value="${c.welcome_min_spend ?? ''}"></label>
        <label class="f"><span>By</span><input id="c-wdead" type="date" value="${esc(c.welcome_deadline || '')}"></label>
        <label class="f"><span>To get</span><input id="c-wrew" value="${esc(c.welcome_reward)}" placeholder="e.g. 30,000 miles"></label>
      </div>
      <label class="f"><span>Notes</span><input id="c-notes" value="${esc(c.notes)}"></label>
      ${editing ? `<label class="ck"><input type="checkbox" id="c-active" ${c.active ? 'checked' : ''}> Still holding this card</label>` : ''}
      <div class="actions"><button class="pri" type="submit">${editing ? 'Save card' : 'Add card'}</button><button type="button" id="c-cancel">Cancel</button>${editing ? '<button type="button" class="danger" id="c-del">Delete</button>' : ''}</div>
    </form>`;
  },
  bind() {
    const f = $('#cf');
    const sync = () => {
      const t = eng.catalog[$('#c-cat').value];
      $('#c-rules').innerHTML = `<div class="tiny muted">${esc(t.issuer)} · ${t.annual_fee ? esc(M(t.annual_fee)) + ' annual fee' : 'no annual fee'}${t.first_year_free ? ' (first year free)' : ''}</div>${rulesHtml(t, null)}`;
      const chosen = new Set(S.cform.catalog_id === t.id ? S.cform.selected_categories : []);
      $('#c-sel').innerHTML = t.selectable_categories.length ? `<p class="f" style="margin-top:14px">Bonus categories you picked with the bank (up to ${t.max_selections || 1})</p>${t.selectable_categories.map(s => `<label class="ck"><input type="checkbox" name="c-selc" value="${esc(s)}" ${chosen.has(s) ? 'checked' : ''}> ${esc(s.replace(/_/g, ' '))}</label>`).join('')}` : '';
      const nick = $('#c-nick'); if (!nick.value || nick.dataset.auto) { nick.value = t.id === 'generic' ? '' : t.name.replace(/\s*\(.*\)\s*$/, ''); nick.dataset.auto = '1'; }
    };
    $('#c-nick').addEventListener('input', e => delete e.target.dataset.auto);
    if (!S.cform.id) $('#c-nick').dataset.auto = '1';
    $('#c-cat').onchange = sync; sync();
    $('#c-cancel').onclick = () => { S.editCard = null; location.hash = 'cards'; };
    const del = $('#c-del');
    if (del) del.onclick = async () => {
      const n = Object.values(data().tx).filter(x => x.card_id === S.cform.id).length;
      if (!(await ask('Delete this card?', n ? `Its ${plural(n, 'transaction')} stay, shown as "Cash / other". To keep its history, untick "Still holding this card" instead.` : 'This removes it from your wallet.', 'Delete'))) return;
      await Store.put('wallet', Object.assign({}, S.cform, { deleted: true })); S.editCard = null; toast('Card deleted.'); location.hash = 'cards';
    };
    f.addEventListener('submit', async e => {
      e.preventDefault();
      const t = eng.catalog[$('#c-cat').value];
      const sel = $$('input[name=c-selc]:checked').map(x => x.value);
      if (t.max_selections && sel.length > t.max_selections) { toast(`Pick at most ${t.max_selections} categories.`); return; }
      const last4 = $('#c-last4').value.trim(), sday = parseInt($('#c-sday').value, 10);
      if (last4 && !/^\d{1,4}$/.test(last4)) { toast('Last 4 digits: numbers only.'); return; }
      if (!(sday >= 1 && sday <= 31)) { toast('Statement day must be 1 to 31.'); return; }
      const rec = Object.assign(shape(CARD, S.cform), {
        catalog_id: t.id, nickname: $('#c-nick').value.trim() || t.name, last4, holder: $('#c-holder').value, statement_day: sday,
        annual_fee_date: $('#c-afdate').value || null, annual_fee_amount: toNum($('#c-afamt').value), approved_date: $('#c-appr').value || null,
        payment_due_days: parseInt($('#c-due').value, 10) || null, credit_limit: toNum($('#c-limit').value), selected_categories: sel,
        custom_min_spend: toNum($('#c-cmin').value), custom_max_spend: toNum($('#c-cmax').value), custom_period: $('#c-cper').value,
        welcome_min_spend: toNum($('#c-wmin').value), welcome_deadline: $('#c-wdead').value || null, welcome_reward: $('#c-wrew').value.trim(),
        notes: $('#c-notes').value.trim(), active: $('#c-active') ? $('#c-active').checked : true });
      if (!rec.id) { rec.id = newId(); rec.created_at = stamp(); }
      await Store.put('wallet', rec); S.editCard = null; S.focusCard = rec.id;
      toast(rec.annual_fee_date ? 'Card saved.' : 'Card saved. Add the annual fee date to get waiver reminders.'); location.hash = 'cards';
    });
  },
};

// ------------------------------------------------------------ Fees and payments
PAGES.fees = {
  tab: 'more',
  view: () => '<div id="fe"></div>',
  update(v) {
    const order = { billed: 0, upcoming: 1, later: 2, none: 3, resolved: 4, no_fee: 5 };
    const sts = eng.activeCards().map(c => E.annualFeeStatus(eng, feeList(), c)).sort((a, b) => order[a.status] - order[b.status] || (a.days_until ?? 9e9) - (b.days_until ?? 9e9));
    const cls = { billed: 'st-bad', upcoming: 'st-warn', later: 'st-info', none: 'st-info', resolved: 'st-ok', no_fee: 'st-ok' };
    const word = { billed: 'Act now', upcoming: 'Coming up', later: 'Later', none: 'No date', resolved: 'Done', no_fee: 'No fee' };
    const dues = E.paymentDues(eng);
    v.querySelector('#fe').innerHTML = `<h1 style="margin-top:20px">Fees and payments</h1>
      <p class="muted small">Banks usually waive the annual fee if you ask: by phone, chat or the app's assistant, ideally within a few weeks of it billing.</p>
      <h2>Annual fees</h2>
      ${sts.map(s => `<article class="panel" style="margin-top:10px"><div class="res-h"><span class="sw" style="${tone(s.card)}"></span><div><b>${esc(eng.cardLabel(s.card.id))}</b><small>${s.amount ? esc(M(s.amount)) : s.amount === 0 ? 'No annual fee' : 'Fee amount not known'}${s.waiver_rate !== null ? ` · waived ${Math.round(s.waiver_rate * 100)}% of the time` : ''}</small></div><span class="pill ${cls[s.status]}">${word[s.status]}</span></div>
        <p class="small" style="margin-top:10px">${esc(s.message)}</p>${['upcoming', 'billed'].includes(s.status) ? `<p class="tiny muted">${esc(s.tip)}</p>` : ''}
        ${s.fee_date !== null && s.amount !== 0 && s.status !== 'resolved' ? `<div class="row" style="margin-top:8px"><button class="sm" data-fee="${esc(s.card.id)}">Log the outcome</button></div>` : ''}
        ${s.status === 'none' ? `<div class="row" style="margin-top:8px"><button class="sm" data-act="edit-card" data-id="${esc(s.card.id)}">Add the date</button></div>` : ''}
        ${s.history.length ? `<p class="tiny muted" style="margin-top:8px">History: ${s.history.map(h => `${esc(D(h.fee_date, '%b %Y'))} ${esc(h.outcome.replace(/_/g, ' '))}`).join(' · ')}</p>` : ''}</article>`).join('') || '<p class="empty">No cards yet.</p>'}
      <h2>Payment due dates</h2>
      <section class="panel">${dues.map(d => `<div class="spread bl"><span>${esc(eng.cardLabel(d.card.id))}<br><span class="tiny muted">statement ${esc(D(d.statement_date, '%d %b'))} · about ${esc(M(d.statement_spend, 0))} tracked</span></span><span class="num ${d.status === 'soon' ? 'st-warn' : ''}" style="text-align:right">${esc(D(d.due_date, '%a %d %b'))}<br><span class="tiny muted">${d.days_until <= 0 ? 'today' : 'in ' + plural(d.days_until, 'day')}</span></span></div>`).join('') || '<p class="muted">No cards yet.</p>'}</section>
      <div class="actions"><button id="ics" ${caps.downloads ? '' : 'hidden'}>Add reminders to my calendar (.ics)</button></div>
      <p class="tiny muted">The calendar file holds annual-fee dates with alarms ${esc(String(settings().af_alert_days))} and 7 days before, payment due dates and welcome-offer deadlines. Import it again after changes.</p>`;
    for (const b of $$('[data-fee]', v)) b.onclick = () => logFee(b.dataset.fee);
    const ics = $('#ics'); if (ics) ics.onclick = () => download('card-reminders.ics', E.buildCalendar(eng)).then(ok => ok && toast('Calendar file saved. Open it to add the reminders.'));
  },
};
async function logFee(cardId) {
  const card = data().wallet[cardId];
  const x = `<label class="f"><span>What happened</span><select id="fo-out"><option value="waived">Waived</option><option value="paid">Paid</option><option value="paid_for_bonus">Paid (for the renewal bonus)</option><option value="cancelled">Cancelled the card</option></select></label>
    <label class="f"><span>When</span><input type="date" id="fo-date" value="${E.iso(today())}"></label>
    <label class="f"><span>How you asked</span><input id="fo-ch" placeholder="phone, chat, app"></label>
    <label class="f"><span>Notes</span><input id="fo-notes"></label>`;
  const d = await ask(`Annual fee: ${eng.cardLabel(cardId)}`, `Fee date ${D(card.annual_fee_date)}. Logging it moves the next reminder on by a year.`, 'Save', x);
  if (!d) return;
  const outcome = $('#fo-out', d).value;
  const ev = shape(FEE, { id: newId(), card_id: cardId, fee_date: card.annual_fee_date, outcome, resolved_on: $('#fo-date', d).value || E.iso(today()),
    channel: $('#fo-ch', d).value.trim(), notes: $('#fo-notes', d).value.trim(), amount: card.annual_fee_amount ?? eng.termsFor(card).annual_fee, created_at: stamp() });
  const upd = Object.assign({}, card);
  if (outcome === 'cancelled') upd.active = false; else upd.annual_fee_date = E.iso(E.addYears(E.dn(card.annual_fee_date), 1));
  await Store.put('fees', ev); await Store.put('wallet', upd);
  toast(outcome === 'cancelled' ? 'Logged. The card is marked as cancelled.' : `Logged. Next reminder: ${D(upd.annual_fee_date)}.`);
}

// ------------------------------------------------------------ Review
PAGES.review = {
  tab: 'more',
  view: () => '<div id="rv"></div>',
  update(v) {
    const n = S.reviewMonths, rv = E.reviewCards(eng, feeList(), n), sug = E.suggestAdditions(eng, n);
    const badge = r => (r.startsWith('KEEP IF') ? 'waive' : r.startsWith('KEEP') ? 'keep' : r === 'DROP' ? 'drop' : '');
    const counts = {};
    for (const r of rv) counts[r.recommendation] = (counts[r.recommendation] || 0) + 1;
    v.querySelector('#rv').innerHTML = `<h1 style="margin-top:20px">Card review</h1>
      <p class="muted small">Each card is judged by what you would lose without it: its rewards minus what your other cards would earn on the same spending, against its annual fee. Check it before each annual fee and each quarter.</p>
      <div class="seg" style="margin-top:12px">${[6, 12].map(k => `<button type="button" data-n="${k}" aria-pressed="${k === n}">Last ${k} months</button>`).join('')}</div>
      <p class="small" style="margin-top:12px">${Object.entries(counts).map(([k, c]) => `${c} ${esc(k.toLowerCase())}`).join(' · ') || 'No active cards.'}</p>
      ${rv.map(r => `<article class="panel" style="margin-top:10px"><div class="res-h"><span class="sw" style="${tone(r.card)}"></span><div><b>${esc(eng.cardLabel(r.card.id))}</b><small>${esc(r.terms.name)}</small></div><span class="badge ${badge(r.recommendation)}">${esc(r.recommendation)}</span></div>
        <dl class="kv"><dt>Adds over your other cards</dt><dd class="num">${esc(M(r.incremental_value, 0))}</dd><dt>Annual fee</dt><dd class="num">${esc(M(r.annual_fee, 0))}</dd><dt>Net</dt><dd class="num ${r.net_value < 0 ? 'st-bad' : 'st-ok'}">${esc(M(r.net_value, 0))}</dd>
        <dt>Spent on it</dt><dd>${esc(M(r.spend, 0))} in ${plural(r.txn_count, 'purchase')} · ${esc(rewardText(r.terms, r.reward))}</dd></dl>
        <ul class="notes">${r.reasons.map(x => `<li class="i">${esc(x)}</li>`).join('')}</ul></article>`).join('')}
      <h2>Cards worth a look</h2>
      ${sug.length ? `<p class="muted small">From the catalog, cards that would have earned more on your actual spending, after their fee.</p>${sug.map(s => `<div class="panel" style="margin-top:10px"><div class="spread"><b>${esc(s.terms.name)}</b><span class="num st-ok">+${esc(M(s.net, 0))} a year</span></div><p class="tiny muted">Would earn about ${esc(M(s.extra_value, 0))} more a year on ${esc(M(s.moved_spend, 0))} of spending; fee ${esc(M(s.annual_fee, 0))}. Check current sign-up offers and the terms before applying.</p></div>`).join('')}` : '<p class="muted small">None of the catalog cards would beat your wallet by more than its fee.</p>'}`;
    for (const b of $$('[data-n]', v)) b.onclick = () => { S.reviewMonths = +b.dataset.n; PAGES.review.update(v); };
  },
};

// ------------------------------------------------------------ Card terms
PAGES.terms = {
  tab: 'more',
  view: () => '<div id="tm"></div>',
  update(v) {
    if (S.editTerms) return; // keep the editor open while data refreshes
    const stale = parseInt(settings().stale_terms_days ?? 90, 10);
    const held = new Set(eng.activeCards().map(c => c.catalog_id));
    const cat = Object.values(eng.catalog).sort((a, b) => held.has(b.id) - held.has(a.id) || a.name.localeCompare(b.name));
    v.querySelector('#tm').innerHTML = `<h1 style="margin-top:20px">Card terms</h1>
      <p class="muted small">The rules every calculation uses. Banks change them a few times a year. To refresh them, ask Claude in a chat: <i>"Check the latest T&amp;Cs for my cards and update my Card Tracker page."</i> Claude can read the bank sites and save the new rules here for both of you.</p>
      ${cat.map(t => { const [age, old] = E.staleness(t, eng.today, stale); return `<details class="panel" style="margin-top:10px"><summary><span style="flex:1"><b>${esc(t.name)}</b>${held.has(t.id) ? ' <span class="pill st-ok">in your wallet</span>' : ''}<br><span class="tiny ${old ? 'st-warn' : 'muted'}">${age === null ? 'Never verified' : `Checked ${plural(age, 'day')} ago`}${t.overridden ? ' · edited here' : ''}${t.broken ? ' · <span class="st-bad">edit has an error, using built-in</span>' : ''} · ${esc(t.confidence)} confidence</span></span></summary>
        ${rulesHtml(t, null)}${t.notes ? `<p class="tiny muted">${esc(t.notes)}</p>` : ''}
        ${t.sources.length ? `<p class="tiny">Sources: ${t.sources.filter(s => /^https:\/\//.test(s)).map((s, i) => `<a href="${esc(s)}" target="_blank" rel="noopener">${i + 1}</a>`).join(' · ')}</p>` : ''}
        <div class="row"><button class="sm" data-edit="${esc(t.id)}">Edit rules</button>${t.overridden ? `<button class="sm ghost" data-reset="${esc(t.id)}">Back to built-in</button>` : ''}</div></details>`; }).join('')}
      <div class="actions"><button data-edit="__new">Add a card that isn't listed</button></div>`;
    for (const b of $$('[data-edit]', v)) b.onclick = () => this.edit(v, b.dataset.edit);
    for (const b of $$('[data-reset]', v)) b.onclick = async () => { if (await ask('Use the built-in rules?', 'Your edits to this card\'s rules are removed.', 'Reset')) await Store.override(b.dataset.reset, null); };
  },
  edit(v, cid) {
    const isNew = cid === '__new';
    const raw = isNew ? { name: 'New card', issuer: '', bank: 'default', reward_type: 'miles', annual_fee: 0, base: { rate: 1.2, block: 1 }, bonuses: [], exclusions: ['@common'], last_verified: E.iso(today()), confidence: 'low', sources: [] }
      : (eng.catalog[cid].raw);
    S.editTerms = true;
    v.querySelector('#tm').innerHTML = `<h1 style="margin-top:20px">${isNew ? 'New card rules' : 'Edit ' + esc(eng.catalog[cid].name)}</h1>
      <p class="muted small">Same format as the desktop app's cards.yaml, written as JSON. Rates: miles per dollar, points per dollar, or cashback as a fraction (0.08 = 8%).</p>
      ${isNew ? '<label class="f"><span>Short id (letters, digits, _)</span><input id="tm-id" placeholder="e.g. sc_smart"></label>' : ''}
      <label class="f"><span>Rules</span><textarea id="tm-json" rows="18" spellcheck="false">${esc(JSON.stringify(raw, null, 2))}</textarea></label>
      <p id="tm-err" class="small st-bad"></p>
      <div class="actions"><button class="pri" id="tm-save">Save rules</button><button id="tm-copy">Copy</button><button id="tm-cancel">Cancel</button></div>`;
    $('#tm-cancel').onclick = () => { S.editTerms = false; this.update(v); };
    $('#tm-copy').onclick = () => navigator.clipboard.writeText($('#tm-json').value).then(() => toast('Copied.'), () => toast('Copy is not allowed here.'));
    $('#tm-save').onclick = async () => {
      const id = isNew ? $('#tm-id').value.trim() : cid;
      if (!/^[a-z0-9_]{2,40}$/.test(id)) { $('#tm-err').textContent = 'Use 2 to 40 lowercase letters, digits or _ for the id.'; return; }
      if (isNew && eng.catalog[id]) { $('#tm-err').textContent = 'That id is taken.'; return; }
      let obj;
      try { obj = JSON.parse($('#tm-json').value); E.validateCard(id, obj); } catch (e) { $('#tm-err').textContent = 'Not saved: ' + (e.message || e); return; }
      await Store.override(id, obj); S.editTerms = false; toast('Rules saved. Every calculation now uses them.'); this.update(v);
    };
  },
};

// ------------------------------------------------------------ Setup
PAGES.setup = {
  tab: 'more',
  view() {
    const s = settings(), cats = E.categoryNames().filter(c => c !== 'Other'), m = E.fmt(today(), '%Y-%m');
    const over = (s.month_overrides || {})[m];
    return `<h1 style="margin-top:20px">Setup</h1>
    <section class="panel" style="margin-top:14px"><h3>You</h3>
      <div class="seg" style="margin-top:10px">${users().map(u => `<button type="button" data-me="${esc(u)}" aria-pressed="${u === S.me}">${esc(u)}</button>`).join('')}</div>
      <p class="tiny muted" style="margin-top:8px">Only you see this choice. New spending is marked as yours.</p>
      <label class="f"><span>Household names, separated by commas</span><input id="s-users" value="${esc(users().join(', '))}"></label></section>
    <section class="panel" style="margin-top:14px"><h3>Budget</h3>
      <div class="grid2"><label class="f"><span>Monthly budget (S$)</span><input id="s-budget" inputmode="decimal" value="${esc(s.monthly_budget)}"></label>
      <label class="f"><span>This month only (S$)</span><input id="s-over" inputmode="decimal" value="${over ?? ''}" placeholder="same as usual"></label></div>
      <div class="grid2">${cats.map(c => `<label class="f"><span>${esc(c)}</span><input data-cat="${esc(c)}" inputmode="decimal" value="${(s.category_budgets || {})[c] ?? ''}" placeholder="no limit"></label>`).join('')}</div></section>
    <section class="panel" style="margin-top:14px"><h3>Values and reminders</h3>
      <div class="grid2"><label class="f"><span>One mile is worth (S$)</span><input id="s-mile" inputmode="decimal" value="${esc(s.mile_value)}"></label>
      <label class="f"><span>One point is worth (S$)</span><input id="s-point" inputmode="decimal" value="${esc(s.point_value)}"></label>
      <label class="f"><span>Annual fee reminder (days before)</span><input id="s-af" type="number" min="1" max="120" value="${esc(s.af_alert_days)}"></label>
      <label class="f"><span>Payment reminder (days before)</span><input id="s-pay" type="number" min="1" max="30" value="${esc(s.payment_alert_days)}"></label>
      <label class="f"><span>Flag card terms older than (days)</span><input id="s-stale" type="number" min="7" max="720" value="${esc(s.stale_terms_days)}"></label></div>
      <p class="tiny muted" id="s-saved" style="margin-top:10px">Changes save as you type.</p></section>
    <section class="panel" style="margin-top:14px"><h3>Sharing</h3>
      <p class="small">${S.mode === 'db' ? 'Everything here is stored with this page. Anyone you share it with sees the same cards, spending and settings.' : S.mode === 'sample' ? 'You are looking at sample data.' : 'This copy only saves on this device.'}</p>
      <ol class="small" style="padding-left:20px"><li>On claude.ai, open this page and tap <b>Share</b>.</li><li>Add your spouse's email and give them <b>Contributor</b> access, so they can log spending too.</li><li>They open the link while signed in to Claude, on their phone or computer.</li></ol></section>
    <section class="panel" style="margin-top:14px"><h3>Backup and calendar</h3>
      <p class="small muted">The backup file uses the same format as the desktop app, so you can move data either way.</p>
      <div class="row" style="margin-top:8px"><button id="s-export" ${caps.downloads ? '' : 'hidden'}>Save a backup (.json)</button><button id="s-copy">Copy backup</button><button id="s-ics" ${caps.downloads ? '' : 'hidden'}>Calendar (.ics)</button></div>
      <label class="f"><span>Restore or import a backup file</span><input type="file" id="s-import" accept=".json,application/json"></label></section>
    <section class="panel" style="margin-top:14px"><h3>Start over</h3><p class="small muted">Deletes every card, transaction, fee record and setting, for everyone. Save a backup first.</p><button class="danger" id="s-erase">Erase all data</button></section>`;
  },
  bind(v) {
    for (const b of $$('[data-me]', v)) b.onclick = () => { Store.me(b.dataset.me); for (const x of $$('[data-me]', v)) x.setAttribute('aria-pressed', x === b); };
    let t = null;
    v.addEventListener('input', e => {
      if (e.target.type === 'file') return;
      clearTimeout(t); $('#s-saved').textContent = 'Saving…';
      t = setTimeout(async () => {
        if (!v.isConnected) return;
        const s = Object.assign({}, settings()), m = E.fmt(today(), '%Y-%m');
        const names = $('#s-users').value.split(',').map(x => x.trim()).filter(Boolean);
        if (names.length) s.users = [...new Set(names)].slice(0, 6);
        const n = (id, def) => { const x = toNum($(id).value); return x === null ? def : x; };
        s.monthly_budget = n('#s-budget', 0);
        s.month_overrides = Object.assign({}, s.month_overrides || {});
        const ov = toNum($('#s-over').value); if (ov === null) delete s.month_overrides[m]; else s.month_overrides[m] = ov;
        s.category_budgets = {};
        for (const i of $$('[data-cat]', v)) { const x = toNum(i.value); if (x !== null && x > 0) s.category_budgets[i.dataset.cat] = x; }
        s.mile_value = n('#s-mile', 0.015); s.point_value = n('#s-point', 0.005);
        s.af_alert_days = Math.round(n('#s-af', 30)); s.payment_alert_days = Math.round(n('#s-pay', 5)); s.stale_terms_days = Math.round(n('#s-stale', 90));
        if (S.mode === 'sample') { S.sample.settings = s; changed(); sampleNudge(); } else await Store.settings(s);
        $('#s-saved').textContent = 'Saved.';
      }, 700);
    });
    const exp = () => JSON.stringify(exportAll(), null, 1);
    $('#s-export').onclick = () => download(`card-tracker-backup-${E.iso(today())}.json`, exp()).then(ok => ok && toast('Backup saved.'));
    $('#s-copy').onclick = () => navigator.clipboard.writeText(exp()).then(() => toast('Backup copied. Paste it into a note or email to yourself.'), () => toast('Copy is not allowed here.'));
    $('#s-ics').onclick = () => download('card-reminders.ics', E.buildCalendar(eng));
    $('#s-import').onchange = async e => { const f = e.target.files[0]; if (f) { await importFile(f); e.target.value = ''; } };
    $('#s-erase').onclick = async () => {
      if (S.mode === 'sample') { toast('This is sample data; nothing is saved.'); return; }
      const d = await ask('Erase everything?', 'Type ERASE to delete all cards, spending, fee records and settings for everyone using this tracker.', 'Erase', '<input id="er-in" autocomplete="off">');
      if (!d || $('#er-in', d).value.trim() !== 'ERASE') return;
      await Store.eraseAll(); toast('All data erased.'); location.hash = 'home';
    };
  },
};
function exportAll() {
  const d = data();
  return { exported_at: stamp(), app: 'card-tracker-phone', transactions: Object.values(d.tx), wallet: Object.values(d.wallet), fee_events: Object.values(d.fees),
    merchant_mcc: Object.values(d.maps), settings: [Object.assign({ id: 'settings' }, settings())],
    card_overrides: Object.entries(d.overrides).map(([id, card]) => ({ id, card })), tnc_snapshots: [] };
}
async function importFile(file) {
  let j;
  try { j = JSON.parse(await file.text()); } catch (e) { toast('That file is not a backup (not valid JSON).'); return; }
  if (!j || typeof j !== 'object' || Array.isArray(j)) { toast('That file is not a backup.'); return; }
  const okId = id => /^[A-Za-z0-9_.~:@+-]{1,120}$/.test(String(id)) && id !== '.' && id !== '..';
  const arr = k => (Array.isArray(j[k]) ? j[k].filter(r => r && typeof r === 'object' && !r.deleted && r.id && okId(r.id)) : []);
  const tx = arr('transactions').filter(r => /^\d{4}-\d{2}-\d{2}/.test(String(r.txn_date))).map(r => shape(TXN, Object.assign({}, r, { txn_date: String(r.txn_date).slice(0, 10) })));
  const wallet = arr('wallet').map(r => shape(CARD, r)), fees = arr('fee_events').map(r => shape(FEE, r)), maps = arr('merchant_mcc').map(r => shape(MAP, r));
  const sets = arr('settings')[0], ovs = arr('card_overrides').filter(o => o.card && /^[A-Za-z0-9_.-]{1,60}$/.test(o.id));
  if (!tx.length && !wallet.length && !fees.length) { toast('No cards or transactions found in that file.'); return; }
  const parts = [plural(wallet.length, 'card'), plural(tx.length, 'transaction'), plural(fees.length, 'fee record'), plural(maps.length, 'saved MCC')];
  if (!(await ask('Import this backup?', `${parts.join(', ')}${sets ? ', and settings' : ''}. Items already here with the same id are replaced; nothing else is deleted.`, 'Import'))) return;
  if (S.mode === 'sample') { S.leftSample = true; S.mode = S.realMode || 'local'; S.sample = null; showBanner(); }
  toast('Importing…');
  for (const c of wallet) await Store.put('wallet', c);
  for (const f of fees) await Store.put('fees', f);
  for (const m of maps) await Store.put('maps', m);
  for (const o of ovs) await Store.override(o.id, o.card);
  await Store.txBulk(tx);
  if (sets) { const s = Object.assign({}, data().settings); for (const k of Object.keys(E.DEFAULT_SETTINGS)) if (sets[k] !== undefined) s[k] = sets[k]; await Store.settings(s); }
  toast(`Imported ${parts.join(', ')}.`); location.hash = 'home';
}

// ------------------------------------------------------------ More
PAGES.more = {
  view: () => '<div id="mo"></div>',
  update(v) {
    const fees = eng.activeCards().map(c => E.annualFeeStatus(eng, feeList(), c)).filter(s => s.days_until !== null && s.status !== 'resolved' && s.amount !== 0).sort((a, b) => a.days_until - b.days_until);
    const stale = Object.values(eng.catalog).filter(t => eng.activeCards().some(c => c.catalog_id === t.id) && E.staleness(t, eng.today, parseInt(settings().stale_terms_days ?? 90, 10))[1]).length;
    const f = fees[0];
    v.querySelector('#mo').innerHTML = `<h1 style="margin-top:20px">More</h1><nav class="more" style="margin-top:10px">
      <a href="#cards">Cards<span>${plural(eng.activeCards().length, 'active card')}</span></a>
      <a href="#fees">Fees and payments<span>${f ? `${esc(eng.cardLabel(f.card.id))}: ${f.days_until < 0 ? 'billed' : 'in ' + plural(f.days_until, 'day')}` : 'no fees due'}</span></a>
      <a href="#review">Card review<span>keep or drop each card</span></a>
      <a href="#terms">Card terms<span>${stale ? `${stale} may be out of date` : 'up to date'}</span></a>
      <a href="#setup">Setup<span>budget, sharing, backup</span></a></nav>
      <p class="tiny muted" style="margin-top:20px">Rewards follow the card terms on the Card terms page. Banks change terms and decide MCCs, so check big purchases against your bank's own rules.</p>`;
  },
};

boot();
}
