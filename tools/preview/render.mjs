// Adapted from decky-atlas8's tools/preview (BSD-3-Clause, see LICENSE).
// Copyright (c) 2026, David Melikidze; Original Copyright (c) 2022-2024, Steam Deck Homebrew.
//
// Renders the exact release module (dist/index.js) in Chromium with stand-ins for Steam and Decky, for every
// scenario in scenarios.ts: out/preview/qam-<scenario>.png (300 CSS px wide, full panel height) and the XeSS page
// at 923x519 and 923x577 (Steam's picture at 1920x1080 and 1920x1200, UI scale 2.0812): page-games, page-settings
// (through the checks card's View checks), page-installed, page-diagnostics (its tab) for God of War, and
// page-alone (Alone in the Dark's Game settings: the GPU hang and the missing bridge). Checks: no horizontal
// overflow, no clipped controls, no console or page errors, every backend method answered, everything unregistered
// on dismount, and the subject following a game start after a manual choice (S10). The Games tab is also shot while
// its cards fill in (page-games-filling-*.png: three game_card answers, the rest held).
//   PREVIEW_DEPS=<folder with react@19.1.1 react-dom@19.1.1 esbuild playwright-core> [CHROME=<binary>] \
//     [PREVIEW_ONLY=s2,s10] node tools/preview/render.mjs
import assert from 'node:assert/strict';
import { mkdirSync, readdirSync, readFileSync, rmSync, statSync } from 'node:fs';
import { createRequire } from 'node:module';
import { join, resolve } from 'node:path';

const root = resolve(import.meta.dirname, '../..');
const out = join(root, 'out/preview');
const deps = process.env.PREVIEW_DEPS;
assert.ok(deps, 'Set PREVIEW_DEPS to a folder with react@19.1.1, react-dom@19.1.1, esbuild and playwright-core');
const need = createRequire(join(deps, 'package.json'));
const { chromium } = need('playwright-core');
const react = need('react/package.json').version;
assert.match(react, /^19\.1\./);
assert.equal(need('react-dom/package.json').version, react);

const built = statSync(join(root, 'dist/index.js')).mtimeMs;
const newer = readdirSync(join(root, 'src'), { recursive: true }).filter(f => statSync(join(root, 'src', f)).mtimeMs > built);
assert.deepEqual(newer, [], 'src changed after dist/index.js: run pnpm build first');
const release = readFileSync(join(root, 'dist/index.js'), 'utf8');
assert.doesNotMatch(release, /^import /m, 'dist/index.js must take React, @decky/ui and @decky/api from Steam');
const backend = readFileSync(join(root, 'src/backend.ts'), 'utf8');
const methods = [...backend.matchAll(/callable<[\s\S]*?>\(\s*"([a-z_]+)",?\s*\)/g)].map(m => m[1]);
assert.ok(methods.length > 30, 'backend methods not found in src/backend.ts');
const DETAILS = '/decky-xess/details';
const SCALE = 2.0812;
const SCENARIOS = ['s1', 's2', 's3', 's4', 's5', 's6', 's7', 's8', 's9', 's10', 's11', 's12'];
const only = process.env.PREVIEW_ONLY?.split(',');

const host = await need('esbuild').build({
  entryPoints: [join(import.meta.dirname, 'entry.tsx')], bundle: true, write: false, jsx: 'automatic', format: 'iife',
  alias: { react: join(deps, 'node_modules/react'), 'react-dom': join(deps, 'node_modules/react-dom') },
  define: { 'process.env.NODE_ENV': '"production"' }, logLevel: 'warning',
});

const button = (scope, name) => scope.getByRole('button', { name, exact: true });
/** The Quick Access checks card: five marks, the leading reason and "View checks ›". */
const checks = scope => scope.getByRole('button', { name: /View checks/ });

/** Until the panel stops asking the backend (no call for 300 ms). */
async function settle(page) {
  let last = -1;
  for (let i = 0; i < 40; ++i) {
    const n = await page.evaluate(() => window.preview.calls.length);
    if (n === last) return;
    last = n;
    await page.waitForTimeout(300);
  }
  throw new Error('the panel kept calling the backend');
}

const geometry = () => {
  const describe = el => `${el.tagName.toLowerCase()}${el.className && typeof el.className === 'string'
    ? '.' + el.className.trim().split(/\s+/).join('.') : ''} "${(el.textContent ?? '').trim().slice(0, 40)}"`;
  const controls = scope => [...scope.querySelectorAll('button, input, select, [role=switch], [tabindex]:not([tabindex="-1"])')]
    .filter(el => !el.closest('.chrome'));
  /** Horizontal overflow: boxes and text past the right edge, and horizontal scrollers. */
  function overflow(scope, right) {
    const bad = [];
    for (const el of scope.querySelectorAll('*')) {
      const r = el.getBoundingClientRect();
      if (r.width && (r.right > right + 0.5 || r.left < -0.5)) bad.push(`box ${describe(el)} ${r.left.toFixed(1)}–${r.right.toFixed(1)}`);
      const cs = getComputedStyle(el);
      if (cs.overflowX !== 'visible' && el.scrollWidth > el.clientWidth + 1) bad.push(`scrolls ${describe(el)} by ${el.scrollWidth - el.clientWidth}`);
    }
    const walk = document.createTreeWalker(scope, NodeFilter.SHOW_TEXT);
    for (let node = walk.nextNode(); node; node = walk.nextNode()) {
      const range = document.createRange();
      range.selectNodeContents(node);
      for (const r of range.getClientRects()) {
        if (r.right > right + 0.5) bad.push(`text "${node.textContent.trim().slice(0, 40)}" to ${r.right.toFixed(1)}`);
      }
    }
    return bad;
  }
  /** Controls cut by an ancestor that does not scroll, or with no size. */
  function cut(scope) {
    const bad = [];
    for (const el of controls(scope)) {
      const r = el.getBoundingClientRect();
      if (!r.width || !r.height) { bad.push(`no size ${describe(el)}`); continue; }
      for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
        const cs = getComputedStyle(p);
        if (cs.overflowX === 'visible' && cs.overflowY === 'visible') continue;
        const b = p.getBoundingClientRect();
        if (!/auto|scroll/.test(cs.overflowX) && (r.left < b.left - 0.5 || r.right > b.right + 0.5)) bad.push(`cut ${describe(el)} by ${describe(p)}`);
        if (!/auto|scroll/.test(cs.overflowY) && (r.top < b.top - 0.5 || r.bottom > b.bottom + 0.5)) bad.push(`cut ${describe(el)} by ${describe(p)}`);
      }
    }
    return bad;
  }
  return { describe, controls, overflow, cut };
};

/** The QAM panel: 300 px, nothing past its right edge, no control cut off. */
async function qamFit(page) {
  const result = await page.evaluate(geo => {
    const g = eval(`(${geo})()`);
    const qam = document.querySelector('.qam');
    return { width: document.documentElement.scrollWidth, overflow: g.overflow(qam, qam.getBoundingClientRect().right),
      clipped: g.cut(qam), height: Math.ceil(qam.getBoundingClientRect().height) };
  }, String(geometry));
  assert.deepEqual({ width: result.width, overflow: result.overflow, clipped: result.clipped },
    { width: page.viewportSize().width, overflow: [], clipped: [] });
  return result.height;
}

/** A page between Steam's header (40 px) and footer (42 px): every control reachable, nothing past the right edge. */
async function pageFit(page) {
  const result = await page.evaluate(geo => {
    const g = eval(`(${geo})()`);
    const top = 40, bottom = innerHeight - 42;
    const scrollers = [document.scrollingElement, ...document.querySelectorAll('*')].filter(el => {
      const cs = getComputedStyle(el);
      return (el === document.scrollingElement || /auto|scroll/.test(cs.overflowY)) && el.scrollHeight > el.clientHeight + 1;
    });
    const hidden = [];
    for (const end of ['top', 'bottom']) {
      // A control under the header at the top of every scroller, or under the footer at the end, is out of reach.
      for (const s of scrollers) s.scrollTop = end === 'top' ? 0 : s.scrollHeight;
      for (const el of g.controls(document.body)) {
        const r = el.getBoundingClientRect();
        if (end === 'top' && r.bottom > 0 && r.top < top - 0.5) hidden.push(`under the header ${g.describe(el)}`);
        if (end === 'bottom' && r.top < innerHeight && r.bottom > bottom + 0.5) hidden.push(`under the footer ${g.describe(el)}`);
        if (r.height > bottom - top) hidden.push(`taller than the page ${g.describe(el)}`);
      }
    }
    for (const s of scrollers) s.scrollTop = 0;
    return { width: document.documentElement.scrollWidth, overflow: g.overflow(document.body, innerWidth),
      clipped: [...new Set([...g.cut(document.body), ...hidden])],
      scroll: Math.max(0, ...scrollers.map(s => s.scrollHeight - s.clientHeight)) };
  }, String(geometry));
  assert.deepEqual({ width: result.width, overflow: result.overflow, clipped: result.clipped },
    { width: page.viewportSize().width, overflow: [], clipped: [] });
  return result.scroll;
}

async function dispose(page) {
  assert.deepEqual(await page.evaluate(() => window.preview.dispose()), { routes: 0, listeners: 0, lifetime: 0, appDetails: 0 });
}

const reports = page => page.evaluate(() => window.preview.calls.filter(c => c[0] === 'game_report').map(c => c[1]));

export async function preview() {
  mkdirSync(out, { recursive: true });
  // A full run writes every shot again: no picture of an earlier layout stays behind.
  if (!only) for (const f of readdirSync(out)) if (f.endsWith('.png')) rmSync(join(out, f));
  const errors = [];
  const browser = await chromium.launch({ executablePath: process.env.CHROME || undefined });
  async function open(scenario, path, width, height, query = '') {
    const page = await browser.newPage({ viewport: { width, height }, deviceScaleFactor: SCALE });
    page.setDefaultTimeout(4000);
    page.on('pageerror', e => errors.push(`${scenario} ${path}: ${e}`));
    page.on('console', msg => { if (msg.type() === 'error') errors.push(`${scenario} ${path}: ${msg.text()}`); });
    await page.route('**/*', route => {
      const p = new URL(route.request().url()).pathname;
      if (p === '/') return route.fulfill({ contentType: 'text/html', body:
        '<!doctype html><meta charset="utf-8"><div id="root"></div><script src="/host.js"></script>' });
      if (p === '/host.js') return route.fulfill({ contentType: 'text/javascript', body: host.outputFiles[0].text });
      if (p === '/dist/index.js') return route.fulfill({ contentType: 'text/javascript', body: release });
      return route.abort();
    });
    await page.goto(`http://preview.test/?s=${scenario}${query}#${path}`);
    await page.waitForFunction(() => window.preview?.page);
    assert.equal(await page.evaluate(() => Object.isFrozen(window.SP_JSX) && window.SP_REACT.version), react);
    await page.evaluate(() => document.fonts.ready);
    await settle(page);
    return page;
  }

  async function qam(scenario, act) {
    const page = await open(scenario, 'qam', 300, 1200);
    if (act) await act(page);
    const height = await qamFit(page);
    const file = `qam-${scenario}.png`;
    await page.locator('.qam').screenshot({ path: join(out, file) });
    console.log(`${file}: 300x${height}`);
    return page;
  }

  try {
    const page = await open('s1', 'qam', 300, 800);
    const answered = await page.evaluate(() => window.preview.rpcMethods);
    assert.deepEqual(methods.filter(m => !answered.includes(m)), [], 'backend methods without a preview answer');
    await page.close();
    // The Games tab's data, as the views will ask for it: the overview at once, the cards one by one.
    const games = await open('s10', 'qam', 300, 800, '&hold=1');
    const data = await games.evaluate(async () => {
      const api = window.__DECKY_SECRET_INTERNALS_DO_NOT_USE_OR_YOU_WILL_BE_FIRED_deckyLoaderAPIInit.connect(2, 'check');
      const overview = await api.call('games_overview');
      const first = await api.call('game_card', 1593500);
      let second = null;
      const pending = api.call('game_card', 594650).then(c => { second = c; });
      await new Promise(r => setTimeout(r, 300));
      const held = second === null;
      window.preview.releaseCards();
      await pending;
      return { order: overview.map(e => e.appid), cards: overview.filter(e => e.card).map(e => e.appid), held,
        first: first.state, second: second.state };
    });
    assert.deepEqual(data, { order: [1182900, 1310410, 1091500, 1593500, 990080, 750920, 2124490, 1086940, 9000001, 2144740,
      367520, 594650, 264710], cards: [1182900], held: true, first: 'pass', second: 'neutral' });
    await games.close();

    for (const s of SCENARIOS) {
      if (only && !only.includes(s)) continue;
      const act = {
        // Switching on XMX for every game downloads the package: the panel shows its progress.
        s6: async page => {
          await page.getByRole('switch', { name: /XMX for every game/ }).click();
          await button(page, 'Switch on').click();
          await page.getByText(/Downloading xess-xmx-linux/).first().waitFor();
          await page.waitForTimeout(200);
          assert.ok((await page.evaluate(() => window.preview.calls)).some(c => c[0] === 'setup_package'));
        },
        // No game ever: no subject, although Steam's app overviews exist (every time played is 0).
        s1: async page => {
          assert.deepEqual(await reports(page), []);
        },
        // No plugin record of a last game: Steam's most recently played installed game, not recorded as the plugin's.
        s11: async page => {
          await page.getByText('Shadow of the Tomb Raider', { exact: true }).first().waitFor();
          await page.getByText(/last played/i).first().waitFor();
          assert.deepEqual([...new Set(await reports(page))], [750920]);
          assert.ok(!(await page.evaluate(() => window.preview.calls)).some(c => c[0] === 'set_last_played'));
        },
        // A manual choice lasts until the next game start (the panel was open, then reopened).
        s10: async page => {
          await page.getByText('A Plague Tale: Requiem', { exact: true }).first().waitFor();
          await page.getByText(/last played/i).first().waitFor();
          await button(page, 'Games').click();
          assert.equal(await page.evaluate(() => window.preview.page), DETAILS);
          await settle(page);
          await page.getByRole('button', { name: 'God of War' }).first().click();
          await settle(page);
          await page.evaluate(() => window.preview.showPage('qam'));
          await settle(page);
          await page.getByText('God of War', { exact: true }).first().waitFor();
          await page.getByText(/selected/i).first().waitFor();
          assert.equal((await reports(page)).at(-1), 1593500);
          await qamFit(page);
          await page.locator('.qam').screenshot({ path: join(out, 'qam-s10-chosen.png') });
          console.log('qam-s10-chosen.png: God of War, chosen by hand');
          const before = (await reports(page)).length;
          await page.evaluate(() => window.preview.start(1091500));
          await page.waitForTimeout(700); // the delayed re-read after a lifetime event
          await settle(page);
          await page.getByText('Cyberpunk 2077', { exact: true }).first().waitFor();
          await page.getByText(/running/i).first().waitFor();
          assert.equal(await page.getByText('God of War', { exact: true }).count(), 0);
          assert.deepEqual([...new Set((await reports(page)).slice(before))], [1091500]);
          assert.ok((await page.evaluate(() => window.preview.calls)).some(c => c[0] === 'set_last_played' && c[1] === 1091500));
        },
      }[s];
      const page = await qam(s, act);
      await dispose(page);
      await page.close();
    }

    if (!only || only.includes('page')) {
      // How each page is reached from Quick Access: the checks card opens Game settings, Diagnostics is its tab.
      const views = [['games', 's4', ['Games']], ['settings', 's4', [checks]], ['installed', 's4', ['Installed']],
        ['diagnostics', 's4', [checks, 'Diagnostics']], ['alone', 's12', [checks]]];
      for (const height of [519, 577]) {
        for (const [view, scenario, steps] of views) {
          // Games: three cards answer, the rest wait (the fill in progress), then all of them.
          const page = await open(scenario, 'qam', 923, height, view === 'games' ? '&hold=3' : '');
          for (const step of steps) {
            await (typeof step === 'string' ? button(page, step) : step(page)).click();
            await settle(page);
          }
          assert.equal(await page.evaluate(() => window.preview.page), DETAILS);
          if (view === 'games') {
            const filling = `page-games-filling-923x${height}.png`;
            await page.screenshot({ path: join(out, filling) });
            const cards = await page.evaluate(() => window.preview.calls.filter(c => c[0] === 'game_card').length);
            console.log(`${filling}: ${cards ? `3 of ${cards} cards answered` : 'no game_card call yet'}`);
            await page.evaluate(() => window.preview.releaseCards());
            await settle(page);
          }
          const scroll = await pageFit(page);
          const file = `page-${view}-923x${height}.png`;
          await page.screenshot({ path: join(out, file) });
          console.log(`${file}: ${scroll ? `scrolls ${scroll} px` : 'fits'} in ${height - 82} px`);
          await dispose(page);
          await page.close();
        }
      }
    }
  } finally {
    await browser.close();
  }
  assert.deepEqual(errors, []);
  console.log(`dist/index.js · React ${react} · no console or page errors · ${out}`);
}

if (import.meta.main) await preview();
