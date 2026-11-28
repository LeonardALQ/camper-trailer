// Checks that a reader can hide table rows and that the totals leave them out (src/scripts/sheet.ts): on the home
// page's cost table and on the trailer's parts list it hides a row with the row's own button, reads that the total
// fell by that row's raw value, reloads and reads that the row is still hidden, then presses Show all and reads the
// first total again. Light and dark, 1440 px and 390 px wide, by tap on the narrow window. At 1440 px in light it
// also checks that print shows every row with the build's figures, that Delete hides the focused row and Show one
// brings it back, and that without JavaScript the table is as built.
// Usage: node rows-check.mjs [port] [base path, for example /camper-trailer for the GitHub Pages build].
// Writes ../build/shots/rows-check.json and exits 1 if a check fails.
import { chromium } from 'playwright';
import fs from 'node:fs';

const port = process.argv[2] || '8791';
const base = `http://127.0.0.1:${port}${(process.argv[3] || '').replace(/\/$/, '')}`;

// Each table: its page, its sheet, the row to hide (or the most expensive line), the total that must fall, the
// columns (header data-k) whose raw values it falls by, or the nth raw figure of the row, and the footer column whose
// sum must fall by the row's AUD.
// The project cost table and the trailer's parts list are on the Costs page, or on the home and trailer pages before
// the site had one.
const cases = [
  {
    name: 'project cost table', paths: ['/costs/', '/'], sheet: '[data-sheet-key="project-cost"] > .sheet', row: 'box',
    total: '[data-sheet-key="project-cost"] tr.row-total td:nth-child(4)', nth: 2, key: 'project-cost',
  },
  {
    name: 'trailer parts list', paths: ['/costs/', '/trailer/'], sheet: '.sheet:has(> .sheet-frame > table[data-sheet-key="trailer-parts"])',
    total: 'tr.row-total td[data-calc-of="trailer-parts"]', keys: ['aud', 'cont'], foot: 'aud', key: 'trailer-parts',
  },
];
for (const c of cases) {
  for (const p of c.paths) {
    const res = await fetch(base + p).catch(() => null);
    if (res?.ok && (await res.text()).includes(`data-sheet-key="${c.key}"`)) {
      c.path = p;
      break;
    }
  }
  c.path ??= c.paths[0];
}
const views = [
  { width: 1440, height: 900, theme: 'light' },
  { width: 1440, height: 900, theme: 'dark' },
  { width: 390, height: 844, theme: 'light' },
  { width: 390, height: 844, theme: 'dark' },
];

const browser = await chromium.launch();
const results = [];
let failed = 0;

const num = (s) => {
  const m = (s || '').replace(/,/g, '').replace('−', '-').match(/[+-]?\d+(?:\.\d+)?/);
  return m ? Number(m[0]) : null;
};

// The row to hide and the raw values it takes off the total and the footer.
const pick = (page, c) => page.evaluate((c) => {
  const t = document.querySelector(`${c.sheet} table`);
  const heads = [...t.tHead.rows[0].cells];
  const col = (k) => heads.findIndex((h) => h.dataset.k === k);
  const rows = [...t.tBodies[0].rows].filter((x) => x.querySelector('.sheet-hide'));
  const row = c.row ? rows.find((x) => x.dataset.sheetId === c.row)
    : rows.sort((a, b) => Number(b.cells[col('aud')].dataset.v) - Number(a.cells[col('aud')].dataset.v))[0];
  const value = c.keys ? c.keys.reduce((s, k) => s + Number(row.cells[col(k)].dataset.v), 0)
    : Number(row.querySelectorAll('td[data-v]')[c.nth].dataset.v);
  return { id: row.dataset.sheetId, value, aud: c.foot ? Number(row.cells[col(c.foot)].dataset.v) : null };
}, c);

// What the page shows now: the total's text, the row's state, the footer's sum, the line above and the storage.
const read = (page, c, id) => page.evaluate(({ c, id }) => {
  const sheet = document.querySelector(c.sheet);
  const t = sheet.querySelector('table');
  const row = [...t.tBodies[0].rows].find((x) => x.dataset.sheetId === id);
  const total = document.querySelector(c.total);
  const note = sheet.querySelector('.sheet-hidden');
  let foot = null;
  if (c.foot) {
    const col = [...t.tHead.rows[0].cells].findIndex((h) => h.dataset.k === c.foot);
    foot = t.tFoot?.rows[0]?.cells[col]?.textContent.trim() ?? null;
  }
  return {
    total: total.textContent.trim(), was: total.dataset.was ?? null, raw: Number(total.dataset.v),
    hidden: row.classList.contains('sheet-hid'), shown: row.offsetHeight > 0, foot,
    note: note && !note.hidden ? note.textContent.replace(/\s+/g, ' ').trim() : '',
    stored: localStorage.getItem(`ct-hidden:${location.pathname}`),
  };
}, { c, id });

for (const c of cases) {
  for (const v of views) {
    const touch = v.width < 500;
    const context = await browser.newContext({ viewport: { width: v.width, height: v.height }, hasTouch: touch, isMobile: touch });
    await context.addInitScript((t) => localStorage.setItem('starlight-theme', t), v.theme);
    const page = await context.newPage();
    const errors = [];
    page.on('pageerror', (e) => errors.push(String(e)));
    const r = { case: `${c.name} (${c.path}), ${v.width} px, ${v.theme}`, checks: {} };
    const check = (name, ok, detail) => {
      r.checks[name] = { ok, ...detail };
      if (!ok) failed += 1;
    };
    // wait for the sheet's buttons, and open the closed sections around the table
    const open = async () => {
      await page.waitForSelector(`${c.sheet} .sheet-hide`, { state: 'attached', timeout: 30000 });
      await page.evaluate((sel) => {
        for (let d = document.querySelector(sel)?.closest('details'); d; d = d.parentElement?.closest('details') ?? null) d.open = true;
      }, c.sheet);
    };

    await page.goto(base + c.path, { waitUntil: 'domcontentloaded' });
    await open();
    const row = await pick(page, c);
    const first = await read(page, c, row.id);

    // hide the row with its own button, by tap on the narrow window
    const button = page.locator(c.sheet).locator(`tr[data-sheet-id="${row.id}"] .sheet-hide`);
    if (touch) await button.tap();
    else await button.click();
    const hid = await read(page, c, row.id);
    const want = first.raw - row.value;
    const dec = (hid.total.split('.')[1] ?? '').replace(/\D/g, '').length;
    check('the row hides and the total falls by its value', hid.hidden && !hid.shown
      && Math.abs(num(hid.total) - want) <= 0.5 * 10 ** -dec + 1e-6 && hid.was === first.total && /^1 row hidden/.test(hid.note),
    { row: row.id, before: first.total, after: hid.total, falls_by: Math.round(row.value * 100) / 100, note: hid.note });
    if (c.foot) {
      check('the footer\'s sum falls by the row\'s AUD', Math.abs(num(first.foot) - row.aud - num(hid.foot)) < 0.006,
        { before: first.foot, after: hid.foot, aud: row.aud });
    }

    // print shows every row and the build's figures, and the screen keeps the change
    if (v.width === 1440 && v.theme === 'light') {
      await page.emulateMedia({ media: 'print' });
      const printed = await page.evaluate(({ c, id }) => {
        const t = document.querySelector(`${c.sheet} table`);
        const tr = [...t.tBodies[0].rows].find((x) => x.dataset.sheetId === id);
        const total = document.querySelector(c.total);
        const now = total.querySelector('.sheet-now');
        return { shown: tr.offsetHeight > 0, before: getComputedStyle(total, '::before').content,
          now: now ? getComputedStyle(now).display : null, button: getComputedStyle(tr.querySelector('.sheet-hide')).display };
      }, { c, id: row.id });
      await page.emulateMedia({ media: 'screen' });
      check('print shows the hidden row and the build\'s total', printed.shown && printed.before === `"${first.total}"`
        && printed.now === 'none' && printed.button === 'none', printed);
    }

    // after a reload the row is still hidden and the total still down
    await page.reload({ waitUntil: 'domcontentloaded' });
    await open();
    const again = await read(page, c, row.id);
    check('after a reload the row is still hidden', again.hidden && !again.shown && again.total === hid.total && !!again.stored,
      { total: again.total, stored: again.stored });

    // Show all brings the row and the first total back and clears the page's entry in localStorage
    const all = page.locator(c.sheet).locator('.sheet-hidden button', { hasText: 'Show all' });
    if (touch) await all.tap();
    else await all.click();
    const back = await read(page, c, row.id);
    check('Show all brings the row and the first total back', !back.hidden && back.shown && back.total === first.total
      && back.was === null && back.note === '' && back.stored === null && (!c.foot || back.foot === first.foot),
    { total: back.total, first: first.total, foot: back.foot, stored: back.stored });

    // from the keyboard: Delete on the focused row hides it and moves the focus on, and Show one brings it back
    if (!touch && v.theme === 'light') {
      await page.locator(c.sheet).locator(`tr[data-sheet-id="${row.id}"]`).focus();
      await page.keyboard.press('Delete');
      const keyed = await read(page, c, row.id);
      const focus = await page.evaluate(() => document.activeElement?.closest('tr')?.dataset.sheetId ?? null);
      await page.locator(c.sheet).locator('.sheet-hidden select').selectOption(row.id);
      const one = await read(page, c, row.id);
      check('Delete hides the focused row and Show one brings it back', keyed.hidden && keyed.total === hid.total
        && !!focus && focus !== row.id && !one.hidden && one.shown && one.total === first.total,
      { after_delete: keyed.total, focus, after_show_one: one.total });
    }
    check('no script errors', errors.length === 0, { errors });
    results.push(r);
    await context.close();
  }

  // without JavaScript the table is as built: no buttons and the build's total
  const plain = await browser.newContext({ javaScriptEnabled: false, viewport: { width: 1440, height: 900 } });
  const p = await plain.newPage();
  await p.goto(base + c.path, { waitUntil: 'domcontentloaded' });
  const nojs = await p.evaluate((c) => {
    const total = document.querySelector(c.total);
    return { buttons: document.querySelectorAll('.sheet-hide').length, total: total.textContent.trim(),
      built: Math.round(Number(total.dataset.v)).toLocaleString('en-AU') };
  }, c);
  const ok = nojs.buttons === 0 && nojs.total === nojs.built;
  if (!ok) failed += 1;
  results.push({ case: `${c.name}, without JavaScript`, checks: { 'the table is as built': { ok, ...nojs } } });
  await plain.close();
}
await browser.close();
fs.mkdirSync('../build/shots', { recursive: true });
fs.writeFileSync('../build/shots/rows-check.json', JSON.stringify(results, null, 1));
for (const r of results) {
  for (const [name, v] of Object.entries(r.checks)) {
    const { ok, ...detail } = v;
    console.log(`${ok ? 'PASS' : 'FAIL'}  ${r.case}  ${name}  ${JSON.stringify(detail)}`);
  }
}
console.log(failed ? `${failed} check(s) failed` : 'all row checks passed');
process.exit(failed ? 1 : 0);
