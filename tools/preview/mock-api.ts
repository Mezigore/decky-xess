// Adapted from decky-atlas8's tools/preview (BSD-3-Clause, see LICENSE).
// Copyright (c) 2026, David Melikidze; Original Copyright (c) 2022-2024, Steam Deck Homebrew.
//
// Decky's loader API as the release bundle sees it, answering every backend method in src/backend.ts from the
// scenario's fixtures. An unknown method fails the preview.
import { fixtures, reportFor, Scenario } from './scenarios';

export const routes = new Map<string, unknown>();
export const listeners = new Map<string, Set<(event: unknown) => void>>();

const PACKAGE_SIZE = 25856941;
const enabled = { options: '', changed: false, notes: [] as string[] };

export function emit(name: string, event: unknown) {
  listeners.get(name)?.forEach(listener => listener(event));
}

/** The scenario's report decides the card of its games, so that the panel and the Games tab agree. */
function cardFor(s: Scenario, appid: number) {
  if (s.reports[appid]) return reportFor(s, appid).card;
  const cards = fixtures.cards[s.global] as Record<string, unknown>;
  return structuredClone(cards[String(appid)]) ?? { appid, error: 'not installed in a Steam library' };
}

/** ?hold=<n>: answer n cards, keep the rest until window.preview.releaseCards() (a screenshot mid-fill). */
function cardQueue() {
  const hold = new URLSearchParams(location.search).get('hold');
  let answered = 0;
  const held: (() => void)[] = [];
  window.preview.releaseCards = () => held.splice(0).forEach((answer, i) => setTimeout(answer, 80 * (i + 1)));
  return (answer: () => void) => {
    if (hold !== null && answered >= Number(hold)) return held.push(answer);
    ++answered;
    setTimeout(answer, 80);
  };
}

export function handlers(s: Scenario) {
  const queue = cardQueue();
  const plugin: { read_only: boolean; last_played?: number } = { read_only: !!s.readOnly };
  if (s.lastPlayed) plugin.last_played = s.lastPlayed;
  const clone = <T>(value: T): T => structuredClone(value);
  return {
    list_games: () => clone(fixtures.games),
    games_overview: () => {
      // The fixture's order is the backend's; last_played and the cached card follow the scenario.
      const subject = s.running ?? plugin.last_played ?? null;
      const entries = clone(fixtures.overview[s.global]).map((e: Record<string, any>) => ({ ...e,
        last_played: e.appid === plugin.last_played,
        card: e.appid === subject && s.reports[e.appid] ? cardFor(s, e.appid) : null }));
      const known = (e: Record<string, any>) => Object.values(e.plugin).some(Boolean) || e.compat_record || e.last;
      return entries.sort((a, b) => Number(b.last_played) - Number(a.last_played) || Number(!!known(b)) - Number(!!known(a))
        || a.name.toLowerCase().localeCompare(b.name.toLowerCase()));
    },
    game_card: (appid: number) => new Promise(resolve => queue(() => resolve(cardFor(s, appid)))),
    game_report: (appid: number, launchOptions: string, running: boolean) => {
      const report = reportFor(s, appid);
      return { ...report, running: !!running, launch_options: report.found ? report.launch_options : launchOptions };
    },
    remember_compat_tool: () => ({}),
    forget_compat_tool: () => ({}),
    get_plugin_settings: () => clone(plugin),
    set_last_played: (appid: number) => {
      if (!plugin.read_only) plugin.last_played = appid;
      return {};
    },
    set_read_only: (on: boolean) => {
      plugin.read_only = !!on;
      return clone(plugin);
    },
    set_overlay: () => enabled,
    set_frame_generation: () => enabled,
    setup_package: () => new Promise((resolve) => {
      if (!s.download) return resolve({ dir: fixtures.global.active.package.dir, fetched: [] });
      // Steady progress, then it waits: the screenshot shows the download, never its end.
      let done = 0;
      const tick = () => {
        done = Math.min(PACKAGE_SIZE * 0.62, done + PACKAGE_SIZE * 0.155);
        emit('progress', { op: 'setup_package', stage: 'Downloading xess-xmx-linux', done: Math.round(done), total: PACKAGE_SIZE });
        if (done < PACKAGE_SIZE * 0.62) setTimeout(tick, 20);
      };
      tick();
    }),
    enable_game: () => enabled,
    disable_game: () => ({ options: '', changed: false }),
    confirm_options: (_appid: number, readBack: string) => ({ ok: true, expected: readBack, read_back: readBack }),
    retry_pending: () => ({ options: '', changed: false }),
    update_game_settings: (appid: number, settings: Record<string, unknown>) =>
      ({ ...reportFor(s, appid).settings, ...settings }),
    setup_tools: () => clone(fixtures.global.active.tools),
    check_inject: () => ({}),
    reconfigure_inject: () => ({}),
    enable_inject: () => enabled,
    disable_inject: () => enabled,
    global_status: () => clone(fixtures.global[s.global]),
    global_enable: () => ({ ok: true, restart_needed: true, steps: [] }),
    global_disable: () => ({ ok: true, restart_needed: true, steps: [] }),
    restart_game_mode: () => ({ ok: true }),
    driver_choices: (appid: number | null) => clone(appid === null || appid === undefined ? fixtures.drivers.all
      : { ...fixtures.drivers['alone-system'], game: { ...fixtures.drivers['alone-system'].game, appid } }),
    set_game_driver: (_appid: number, _choice: string, launchOptions: string) => ({ options: launchOptions, changed: false }),
    set_default_driver: () => ({ ok: true, restart_needed: true, steps: [] }),
    launch_check: (appid: number) => ({ appid, expects: false, problems: [] }),
    // Alone in the Dark's exit (2026-12-28): the GPU hang and FSR 2.2, as runs.run_result answered it
    run_result: (appid: number) => appid === fixtures.runs.alone.appid ? clone(fixtures.runs.alone)
      : { appid, expects: false, first_after_change: false, offer_main: false, notice: null },
    uninstalled_games: () => [],
    leftover_size: () => ({ folder: null, folder_size: 0 }),
    forget_uninstalled: (appid: number) => ({ appid, done: true, log: [], options_reset: null, compat_reset: null }),
    dependents: () => [],
    remove_everything_plan: () => ({ steps: [] }),
    remove_everything_finish: () => ({ ok: true, left: [], log: [], kept: [] }),
    // Installed (fixtures.py's installed()): the package's update, the XeSS SDK to repair, AMD's loader not needed,
    // Alone in the Dark's files without the bridge its DirectX 11 run needs
    installed_overview: (appid: number | null) => {
      const inventory = fixtures.inventory;
      if (appid === inventory.alone.game.appid) return clone(inventory.alone);
      const none = { before: '', now: '', pending: null, state: 'unchanged', changes: [] };
      return { ...clone(inventory.all), game: appid === null || appid === undefined ? null
        : { appid, files: [], options: none, proton: none, remove_blocked: 'No changes to remove.' } };
    },
    repair_component: () => ({ applies: 'now', left: [], affected: [] }),
    remove_component: () => ({ applies: 'now', left: [], affected: [] }),
    repair_proton: () => ({ applies: 'next_launch', left: [], affected: ['Proton Experimental'] }),
  } as Record<string, (...args: any[]) => unknown>;
}

export function loader(s: Scenario) {
  const rpc = handlers(s);
  const calls: unknown[][] = window.preview.calls;
  const call = async (method: string, ...args: unknown[]) => {
    calls.push(structuredClone([method, ...args]));
    const handler = rpc[method];
    if (!handler) throw new Error(`Preview: no answer for backend method ${method}`);
    return handler(...args);
  };
  window.preview.rpcMethods = Object.keys(rpc);
  return {
    connect: () => ({
      _version: 2,
      call,
      callable: (method: string) => (...args: unknown[]) => call(method, ...args),
      useQuickAccessVisible: () => window.preview.page === 'qam',
      addEventListener(name: string, listener: (event: unknown) => void) {
        if (!listeners.has(name)) listeners.set(name, new Set());
        listeners.get(name)!.add(listener);
        return listener;
      },
      removeEventListener(name: string, listener: (event: unknown) => void) {
        listeners.get(name)?.delete(listener);
        if (!listeners.get(name)?.size) listeners.delete(name);
      },
      toaster: { toast: (toast: unknown) => window.preview.toasts.push(toast) },
      routerHook: {
        addRoute: (path: string, component: unknown) => routes.set(path, component),
        removeRoute: (path: string) => routes.delete(path),
      },
      openFilePicker: () => Promise.reject(new Error('Preview: no file picker')),
    }),
  };
}
