// End-to-end check of the phone page in a phone-sized browser.
//   node tests/phone_e2e.js [backup.json] [screenshot-dir]
// Serves phone/ locally and stands in for Claude's page capabilities (shared db,
// user, sample, downloads) with a store kept here in Node, so two browser pages
// ("me" and "spouse") share data the way two phones would.
const http = require('http');
const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright');

const ROOT = path.join(__dirname, '..', 'phone');
const BACKUP = process.argv[2];
const SHOTS = process.argv[3];
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.json': 'application/json' };

const docs = new Map();
let version = 0;
function merge(a, b) {
  const out = Object.assign({}, a);
  for (const [k, v] of Object.entries(b)) out[k] = v && typeof v === 'object' && !Array.isArray(v) && out[k] && typeof out[k] === 'object' && !Array.isArray(out[k]) ? merge(out[k], v) : v;
  return out;
}
function dbCall(op, p, body) {
  if (op === 'dump') return { version, docs: Object.fromEntries(docs) };
  if (op === 'set') { docs.set(p, JSON.parse(JSON.stringify(body))); version++; return null; }
  if (op === 'update') {
    if (!docs.has(p)) return { error: 'invalid_argument' };
    docs.set(p, merge(docs.get(p), JSON.parse(JSON.stringify(body)))); version++; return null;
  }
  if (op === 'delete') { docs.delete(p); version++; return null; }
  throw new Error('bad op ' + op);
}

const FAKE = `(() => {
  const who = '__WHO__';
  let dump = { version: -1, docs: {} };
  const listeners = [];
  const parent = p => p.split('/').slice(0, -1).join('/');
  const snapDoc = (p) => { const d = dump.docs[p]; return { id: p.split('/').pop(), exists: !!d, data: () => d && JSON.parse(JSON.stringify(d)), metadata: { fromCache: false, hasPendingWrites: false } }; };
  const snapCol = (c) => { const ds = Object.keys(dump.docs).filter(k => parent(k) === c).sort().map(snapDoc); return { docs: ds, size: ds.length, empty: !ds.length, docChanges: () => [], metadata: { fromCache: false, hasPendingWrites: false } }; };
  const deliver = () => { for (const l of listeners) l.next(l.kind === 'doc' ? snapDoc(l.path) : snapCol(l.path)); };
  const pull = async () => { const d = await window.__db('dump'); if (d.version !== dump.version) { dump = d; deliver(); } };
  setInterval(pull, 250);
  const call = async (op, p, body) => { const r = await window.__db(op, p, body); if (r && r.error) throw { code: r.error, message: r.error }; await pull(); };
  const docRef = p => ({ id: p.split('/').pop(), path: p,
    get: async () => { await pull(); return snapDoc(p); },
    set: b => call('set', p, b), update: b => call('update', p, b), delete: () => call('delete', p),
    onSnapshot(next) { const l = { kind: 'doc', path: p, next }; listeners.push(l); setTimeout(() => pull().then(() => next(snapDoc(p))), 30); return () => listeners.splice(listeners.indexOf(l), 1); },
    collection: c => colRef(p + '/' + c) });
  const colRef = c => ({ path: c, doc: id => docRef(c + '/' + (id || Math.random().toString(16).slice(2))),
    get: async () => { await pull(); return snapCol(c); },
    onSnapshot(next) { const l = { kind: 'col', path: c, next }; listeners.push(l); setTimeout(() => pull().then(() => next(snapCol(c))), 30); return () => listeners.splice(listeners.indexOf(l), 1); } });
  window.__prompts = []; window.__saved = [];
  const caps = {
    db: { doc: docRef, collection: colRef },
    user: { id: async () => 'u-' + who, can: async () => true, isOwner: async () => who === 'me', canEdit: async () => true },
    sample: async (input) => { window.__prompts.push(input); return { text: 'Sure: {"mcc":"5814","confidence":"medium","reason":"Food delivery orders go through the app, coded as fast food.","alternates":[{"mcc":"5812","why":"restaurant partners"}]}' }; },
    downloads: { save: async ({ filename, data }) => { window.__saved.push({ filename, size: String(data).length, head: String(data).slice(0, 60) }); return { status: 'saved' }; } },
  };
  window.claude = { use: async n => caps[n] || null };
})();`;

const server = http.createServer((req, res) => {
  const p = path.join(ROOT, decodeURIComponent(req.url.split('?')[0]).replace(/^\/$/, '/index.html'));
  if (!p.startsWith(ROOT) || !fs.existsSync(p)) { res.writeHead(404); return res.end(); }
  res.writeHead(200, { 'content-type': TYPES[path.extname(p)] || 'application/octet-stream' });
  fs.createReadStream(p).pipe(res);
});

const errors = [];
let shotN = 0;
async function shot(page, name) {
  if (!SHOTS) return;
  await page.waitForTimeout(150);
  await page.screenshot({ path: path.join(SHOTS, `${String(++shotN).padStart(2, '0')}-${name}.png`), fullPage: true });
}
async function noSideScroll(page, where) {
  const [sw, cw] = await page.evaluate(() => [document.documentElement.scrollWidth, document.documentElement.clientWidth]);
  if (sw > cw + 1) {
    const culprits = await page.evaluate(() => {
      const w = document.querySelector('main .wrap'); w.style.maxWidth = '390px'; w.style.margin = '0';
      const edge = w.getBoundingClientRect().right - 15;
      const over = e => e.getBoundingClientRect().right > edge + 1 || (e.scrollWidth > e.clientWidth + 1 && e.clientWidth > 0 && getComputedStyle(e).overflowX === 'visible');
      const out = [...w.querySelectorAll('*')].filter(e => over(e) && ![...e.children].some(over) && !e.closest('.wallet,.scroll,.chart'))
        .slice(0, 5).map(e => `${e.tagName.toLowerCase()}.${e.className} "${(e.textContent || '').trim().slice(0, 50)}"`);
      w.style.maxWidth = ''; w.style.margin = '';
      return out;
    });
    errors.push(`${where}: page scrolls sideways (${sw} > ${cw}): ${culprits.join(' | ')}`);
  }
}
function check(cond, msg) { if (!cond) errors.push(msg); else console.log('  ok  ' + msg); }

async function open(browser, url, who, withClaude = true) {
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 1, isMobile: true, hasTouch: true });
  if (withClaude) {
    await ctx.exposeFunction('__db', (op, p, body) => dbCall(op, p, body));
    await ctx.addInitScript(FAKE.replace("'__WHO__'", JSON.stringify(who)));
  }
  const page = await ctx.newPage();
  page.on('pageerror', e => errors.push(`${who} page error: ${e.message}`));
  page.on('console', m => { if (m.type() === 'warning') console.log('  warn', who, m.text()); if (m.type() === 'error') errors.push(`${who} console: ${m.text()}`); });
  await page.goto(url);
  return page;
}

(async () => {
  await new Promise(r => server.listen(0, r));
  const url = `http://127.0.0.1:${server.address().port}/`;
  if (SHOTS) fs.mkdirSync(SHOTS, { recursive: true });
  const browser = await chromium.launch();

  console.log('device-only mode (no Claude capabilities)');
  const solo = await open(browser, url, 'solo', false);
  await solo.waitForSelector('.ccard');
  check(await solo.isVisible('text=Sample household'), 'empty tracker opens on the sample household');
  check(await solo.textContent('#store-chip') === 'Sample', 'status chip says Sample');
  for (const r of ['home', 'which', 'add', 'spending', 'more', 'cards', 'fees', 'review', 'terms', 'setup']) {
    await solo.goto(url + '#' + r); await solo.waitForTimeout(250);
    await noSideScroll(solo, 'sample #' + r);
    await shot(solo, 'sample-' + r);
  }
  await solo.goto(url + '#which');
  await solo.fill('#w-merchant', 'Shopee'); await solo.fill('#w-amount', '120');
  await solo.waitForSelector('.res.best');
  check((await solo.inputValue('#w-mcc')) === '5262', 'Shopee is looked up to MCC 5262');
  check(!(await solo.isVisible('#w-ask')), 'Ask Claude is hidden without the sample capability');
  await shot(solo, 'sample-which-filled');

  console.log('shared mode: me');
  const me = await open(browser, url, 'me');
  await me.waitForSelector('text=Sample household');
  await me.click('[data-act=start]');
  await me.waitForSelector('#cf');
  if (await me.isVisible('#dlg')) await me.click('.pick-me[data-name="Me"]');
  await me.selectOption('#c-cat', 'citi_rewards');
  check((await me.inputValue('#c-nick')) === 'Citi Rewards Card', 'nickname fills from the card product');
  await me.fill('#c-last4', '1111'); await me.fill('#c-sday', '15'); await me.fill('#c-afdate', '2027-01-10');
  await me.click('#cf button[type=submit]');
  await me.waitForSelector('#cd article');
  if (await me.isVisible('#dlg')) await me.click('.pick-me[data-name="Me"]');
  await me.click('[data-act=edit-card]');
  await me.selectOption('#c-cat', 'uob_preferred_visa'); await me.fill('#c-last4', '3333'); await me.fill('#c-sday', '3');
  await me.click('#cf button[type=submit]');
  await me.waitForFunction(() => document.querySelectorAll('#cd article').length === 2);
  check(Object.keys(dbCall('dump').docs).filter(k => k.startsWith('wallet/')).length === 2, 'two cards saved to the shared store');
  await shot(me, 'shared-cards');

  await me.goto(url + '#which');
  await me.fill('#w-merchant', 'GrabFood'); await me.fill('#w-amount', '42.50');
  await me.waitForSelector('.res.best');
  await me.click('#w-ask');
  await me.waitForSelector('text=Claude: 5814');
  check((await me.evaluate(() => window.__prompts[0])).includes('GrabFood'), 'Ask Claude sends the merchant name');
  await me.click('[data-save-map="5814"]');
  await me.waitForTimeout(400);
  check(Object.entries(dbCall('dump').docs).some(([k, v]) => k.startsWith('mcc/') && v.mcc === '5814' && v.source === 'ai'), 'Claude\'s MCC is remembered for the merchant');
  await shot(me, 'shared-which-ai');
  await me.click('.res.best [data-log]');
  await me.waitForSelector('#tf');
  check((await me.inputValue('#t-amount')) === '42.5', 'log form is prefilled from Which card');
  await me.click('#tf button[type=submit]');
  await me.waitForSelector('#w-res');
  await me.goto(url + '#spending');
  await me.waitForSelector('.tx');
  check(await me.isVisible('.tx >> text=GrabFood'), 'logged purchase shows in Spending');
  const txDocs = Object.entries(dbCall('dump').docs).filter(([k]) => k.startsWith('tx/'));
  check(txDocs.length === 1 && Object.keys(txDocs[0][1].items).length === 1, 'purchase saved in the month document');

  console.log('shared mode: spouse');
  const sp = await open(browser, url, 'spouse');
  await sp.waitForSelector('.ccard[data-card]');
  check(!(await sp.isVisible('text=Sample household')), 'spouse sees the real data, not the sample');
  if (await sp.isVisible('#dlg')) await sp.click('.pick-me[data-name="Spouse"]');
  await sp.goto(url + '#add');
  await sp.fill('#t-amount', '88'); await sp.fill('#t-merchant', 'NTUC FairPrice');
  await sp.selectOption('#t-card', { index: 1 });
  await sp.waitForTimeout(200);
  check((await sp.inputValue('#t-mcc')) === '5411', 'merchant lookup fills the MCC on the log form');
  check((await sp.inputValue('#t-by')) === 'Spouse', 'spending is marked as the spouse\'s');
  await sp.click('#tf button[type=submit]');
  await me.waitForSelector('.tx >> text=NTUC FairPrice', { timeout: 4000 }).then(() => check(true, 'me sees the spouse\'s purchase live'), () => check(false, 'me sees the spouse\'s purchase live'));
  const items = Object.values(Object.fromEntries(Object.entries(dbCall('dump').docs).filter(([k]) => k.startsWith('tx/'))))[0].items;
  check(Object.keys(items).length === 2, 'both purchases kept in the same month document (merge, not overwrite)');

  console.log('edit, fees, setup, backup');
  await me.click('.tx >> text=GrabFood');
  await me.waitForSelector('#tf');
  await me.fill('#t-amount', '45'); await me.selectOption('#t-status', 'posted');
  await me.click('#tf button[type=submit]');
  await me.waitForSelector('.tx >> text=S$45.00');
  check(true, 'edited purchase shows the new amount');
  await me.goto(url + '#fees');
  await me.waitForSelector('[data-fee]');
  await me.click('[data-fee]');
  await me.selectOption('#fo-out', 'waived');
  await me.click('#dlg-ok');
  await me.waitForTimeout(500);
  check(Object.entries(dbCall('dump').docs).some(([k, v]) => k.startsWith('fees/') && v.outcome === 'waived'), 'fee outcome logged');
  check(Object.values(dbCall('dump').docs).some(v => v.annual_fee_date === '2028-01-10'), 'next annual fee date moved on a year');
  await shot(me, 'shared-fees');
  await me.goto(url + '#setup');
  await me.fill('#s-budget', '5000');
  await me.waitForTimeout(1000);
  check((dbCall('dump').docs['config/settings'] || {}).monthly_budget === 5000, 'budget saved to shared settings');
  await me.click('#s-export');
  await me.waitForTimeout(300);
  const saved = await me.evaluate(() => window.__saved);
  check(saved.length === 1 && saved[0].filename.endsWith('.json') && saved[0].head.includes('exported_at'), 'backup handed to downloads');
  await me.goto(url + '#fees'); await me.click('#ics'); await me.waitForTimeout(300);
  check((await me.evaluate(() => window.__saved))[1]?.head.startsWith('BEGIN:VCALENDAR'), 'calendar file handed to downloads');

  if (BACKUP) {
    console.log('import a desktop backup');
    await me.goto(url + '#setup');
    await me.setInputFiles('#s-import', BACKUP);
    await me.waitForSelector('#dlg[open]');
    await me.click('#dlg-ok');
    await me.waitForTimeout(2500);
    const n = Object.keys(dbCall('dump').docs).filter(k => k.startsWith('wallet/')).length;
    check(n >= 7, `desktop backup cards imported (${n} cards in the store)`);
    for (const r of ['home', 'which', 'spending', 'cards', 'fees', 'review', 'terms', 'setup']) {
      await me.goto(url + '#' + r); await me.waitForTimeout(300);
      await noSideScroll(me, 'imported #' + r);
      await shot(me, 'imported-' + r);
    }
    await me.goto(url + '#which'); await me.fill('#w-merchant', 'Agoda'); await me.fill('#w-amount', '640'); await me.check('#w-fx');
    await me.waitForSelector('.res.best'); await shot(me, 'imported-which-agoda');
  }
  for (const r of ['home', 'spending', 'cards']) { await sp.goto(url + '#' + r); await sp.waitForTimeout(300); await noSideScroll(sp, 'spouse #' + r); }

  await browser.close(); server.close();
  if (errors.length) { console.log('\nPROBLEMS:\n' + errors.join('\n')); process.exit(1); }
  console.log('\nall checks passed');
})().catch(e => { console.error(e); server.close(); process.exit(1); });
