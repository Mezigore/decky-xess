// Adapted from decky-atlas8's tools/preview (BSD-3-Clause, see LICENSE).
// Copyright (c) 2026, David Melikidze; Original Copyright (c) 2022-2024, Steam Deck Homebrew.
//
// Decky's loader API as the release bundle sees it, answering every backend method in src/backend.ts from the
// scenario's fixtures. An unknown method fails the preview.
import { fixtures, reportFor, Scenario } from './scenarios';

export const routes = new Map<string, unknown>();
export const listeners = new Map<string, Set<(event: unknown) => void>>();

const PACKAGE_SIZE = 33885355;
const enabled = { options: '', changed: false, notes: [] as string[] };

export function emit(name: string, event: unknown) {
  listeners.get(name)?.forEach(listener => listener(event));
}

export function handlers(s: Scenario) {
  const plugin: { read_only: boolean; last_played?: number } = { read_only: !!s.readOnly };
  if (s.lastPlayed) plugin.last_played = s.lastPlayed;
  const clone = <T>(value: T): T => structuredClone(value);
  return {
    list_games: () => clone(fixtures.games),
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
    launch_check: (appid: number) => ({ appid, expects: false, problems: [] }),
    run_result: (appid: number) => ({ appid, expects: false, first_after_change: false }),
    uninstalled_games: () => [],
    leftover_size: () => ({ folder: null, folder_size: 0 }),
    forget_uninstalled: (appid: number) => ({ appid, done: true, log: [], options_reset: null, compat_reset: null }),
    dependents: () => [],
    remove_everything_plan: () => ({ steps: [] }),
    remove_everything_finish: () => ({ ok: true, left: [], log: [] }),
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
