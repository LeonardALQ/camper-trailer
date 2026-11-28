// Closed sections and moved sections, on every page (imported by Footer.astro).
//
// The pages keep their engineering detail in closed <details>. A link to a heading inside one, the 3D viewer's
// "Find in table" or the floor plan's click on a part opens it first, so the reader lands on what they asked for.
// A link to a section that moved to another page in the 28 Nov 2026 restructure is sent on to where it went, so old
// links keep working.

const BASE = import.meta.env.BASE_URL.replace(/\/$/, '');

// page -> { old anchor: new place }, the places relative to the site's base
const MOVED: Record<string, Record<string, string>> = {
  '/trailer/': {
    'parts-list': '/costs/#trailer',
    'totals-by-group': '/costs/#totals-by-group',
    'where-to-save': '/costs/#where-to-save',
    'the-largest-lines': '/costs/#every-priced-line',
    'every-priced-line': '/costs/#every-priced-line',
    checks: '/checks/#trailer',
    'chassis-inputs': '/chassis/#layout-inputs',
    crossmembers: '/chassis/#crossmembers',
    'appliances-and-equipment': '/body/#fit-out',
    'wheels-tyres-and-spares': '/chassis/#running-gear',
    'the-ute-and-the-combination': '/tow-vehicle/#towing',
  },
  '/body/': { checks: '/checks/#trailer' },
  '/chassis/': { checks: '/checks/#trailer' },
  '/electrical/': { 'services-checks': '/checks/#trailer' },
  '/ute-garage/': { checks: '/checks/#bike-box', 'the-ute': '/ute-garage/#loads' },
  '/tow-vehicle/': { 'the-truck-against-the-landcruiser-plan': '/tow-vehicle/#stages' },
};

function page(): string {
  let p = location.pathname;
  if (BASE && p.startsWith(BASE)) p = p.slice(BASE.length);
  return p.endsWith('/') ? p : `${p}/`;
}

// open every closed <details> around an element
function reveal(el: Element): boolean {
  let opened = false;
  for (let d = el.closest('details'); d; d = d.parentElement?.closest('details') ?? null) {
    if (!d.open) {
      d.open = true;
      opened = true;
    }
  }
  return opened;
}

function follow() {
  const id = decodeURIComponent(location.hash.slice(1));
  if (!id) return;
  const to = MOVED[page()]?.[id];
  if (to && !document.getElementById(id)) {
    location.replace(BASE + to);
    return;
  }
  const el = document.getElementById(id);
  if (el && reveal(el)) el.scrollIntoView();
}

follow();
window.addEventListener('hashchange', follow);

// Before the tables' own handler (sheet.ts, on document) finds the row, open the closed section that holds it. A
// capturing listener on window runs before every listener on document.
window.addEventListener(
  'ct:find-row',
  (e) => {
    const ids = ((e as CustomEvent).detail?.ids ?? []) as string[];
    for (const d of Array.from(document.querySelectorAll('.sl-markdown-content details:not([open])'))) {
      const hit = Array.from(d.querySelectorAll('tbody tr')).some((r) => {
        const first = ((r as HTMLTableRowElement).cells[0]?.textContent ?? '').trim();
        return ids.includes(first) || ids.includes(first.split(' ')[0]);
      });
      if (hit) reveal(d.querySelector('tbody tr')!);
    }
  },
  { capture: true },
);
