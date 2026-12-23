/**
 * The subject: the one game the panel and the XeSS page are about.
 *
 * For views:
 *   const s = useSubject(games);   // games: the library list ({ appid, name }[]), for names only; may be []
 *   s.appId        number | null   the game to show; null only when no game was ever seen running and Steam
 *                                  knows no time played for an installed game (first run)
 *   s.badge        "running" | "last" | "selected" | null
 *                                  running: Steam runs it now; last: nothing runs, the last game seen running
 *                                  (kept across Decky restarts), else Steam's most recently played game in
 *                                  `games`; selected: chosen with s.choose (Games tab)
 *   s.name         string | null   the subject's name (Steam's running app, else the library), null if unknown
 *   s.runningId    number | null   the game Steam runs now (differs from appId while badge is "selected")
 *   s.runningName  string | null   its name, or null with nothing running
 *   s.ready        boolean         the saved last game was read; before that, appId null does not mean first run
 *                                  (nor while `games` is still empty: Steam's fallback needs the library)
 *   s.choose(id)   boolean         pick a game until the next game start; null goes back to following Steam.
 *                                  Refused (false) while an operation is busy. Clears the old action result.
 * The hook re-reads Steam when it mounts and whenever the Quick Access menu becomes visible.
 *
 * Outside React:
 *   followRunning(started?)   re-read Steam now; started: a game start was just announced (ends a manual choice).
 *                             index.tsx calls it on every lifetime event, plus once more after a short delay.
 *   currentSubject()          { appId, badge } right now; currentGame() is its appId. Use it to check that the
 *                             subject did not change during an action.
 *   runningAppId(), runningTitle(id?, games?)   Steam's running game (also exported by steam.ts).
 *
 * Detection order: Router.MainRunningApp, then window.SteamUIStore.MainRunningApp, then the games
 * announced by Steam's lifetime notifications since the plugin loaded.
 * Last game: the plugin's own record (settings.json's last_played) first; without one, the installed game with
 * the latest appStore.GetAppOverviewByAppID(id).rt_last_time_played (Steam's "Recent Games").
 *
 * The functions under "Rules" are pure, for tests.
 */
import { useQuickAccessVisible } from "@decky/api";
import { Router } from "@decky/ui";
import { useEffect, useSyncExternalStore } from "react";

import * as backend from "./backend";
import { operations } from "./ops";

// --- Rules ---

export type RunningApp = { appid?: string | number; display_name?: string };
export type Badge = "running" | "last" | "selected" | null;
/** running: Steam's game at the last read; manual: a choice until the next start; last: the last game seen running. */
export type Selection = { running: number | null; manual: number | null; last: number | null };

export const idle: Selection = { running: null, manual: null, last: null };

export function steamId(app?: RunningApp | null): number | null {
  const id = Number(app?.appid);
  return Number.isInteger(id) && id > 0 && id <= 0xffffffff ? id : null;
}

export function detectRunning(router: RunningApp | null | undefined, store: RunningApp | null | undefined,
  announced: Iterable<number>): number | null {
  const [first] = announced;
  return steamId(router) ?? steamId(store) ?? first ?? null;
}

/** A start ends a manual choice, also one seen only as a different game running (a start missed while closed). */
export function observe(s: Selection, running: number | null, started = false): Selection {
  const reset = started || (running !== null && running !== s.running);
  return { manual: reset ? null : s.manual, running, last: running ?? s.last };
}

/** The saved last game only fills in; a game seen in this session wins. */
export function restore(s: Selection, saved: unknown): Selection {
  const id = steamId({ appid: saved as number });
  return s.last === null && id !== null ? { ...s, last: id } : s;
}

export type AppOverview = { rt_last_time_played?: number } | null | undefined;

/** The game Steam saw played last among `ids` (its "Recent Games"); null without any time played. */
export function steamLastPlayed(ids: Iterable<number>, overview: ((id: number) => AppOverview) | undefined): number | null {
  if (!overview) return null;
  let best: number | null = null;
  let latest = 0;
  for (const id of ids) {
    let time = 0;
    try {
      time = Number(overview(id)?.rt_last_time_played) || 0;
    } catch {
      time = 0;
    }
    if (time > latest) {
      latest = time;
      best = id;
    }
  }
  return best;
}

export function choose(s: Selection, id: number | null): Selection {
  return { ...s, manual: id === null || id === s.running ? null : id };
}

export function subject(s: Selection): { appId: number | null; badge: Badge } {
  if (s.manual !== null) return { appId: s.manual, badge: "selected" };
  if (s.running !== null) return { appId: s.running, badge: "running" };
  return { appId: s.last, badge: s.last === null ? null : "last" };
}

// --- Steam ---

// Lifetime events can precede the router update, and a second game can still be running.
const announced = new Set<number>();

export function noteLifetime(appId: number, running: boolean) {
  if (steamId({ appid: appId }) === null) return;
  if (running) announced.add(appId);
  else announced.delete(appId);
}

function storeApp(): RunningApp | null | undefined {
  return (window as Window & { SteamUIStore?: { MainRunningApp?: RunningApp | null } }).SteamUIStore?.MainRunningApp;
}

export function runningAppId(): number | null {
  return detectRunning(Router?.MainRunningApp, storeApp(), announced);
}

/** Null when the game is not running. */
export function runningTitle(id = runningAppId(), games: { appid: number; name: string }[] = []): string | null {
  if (id === null) return null;
  const app = [Router?.MainRunningApp, storeApp()].find((a) => steamId(a) === id);
  if (!app && !announced.has(id)) return null;
  return app?.display_name || games.find((g) => g.appid === id)?.name || `game ${id}`;
}

function appOverview(): ((id: number) => AppOverview) | undefined {
  const store = (window as Window & { appStore?: { GetAppOverviewByAppID?: (id: number) => AppOverview } }).appStore;
  return typeof store?.GetAppOverviewByAppID === "function" ? (id) => store.GetAppOverviewByAppID!(id) : undefined;
}

// --- Store ---

let selection = idle;
let ready = false;
let loading: Promise<void> | undefined;
let saved: number | null = null;
const listeners = new Set<() => void>();

function publish(next: Selection) {
  if (next === selection) return;
  const before = subject(selection).appId;
  selection = next;
  if (subject(next).appId !== before) operations.clearStatus();
  listeners.forEach((notify) => notify());
}

function loadSaved() {
  loading ??= backend.getPluginSettings().then((s) => {
    saved = steamId({ appid: s.last_played });
    publish(restore(selection, saved));
  }, (error) => console.warn("decky-xess: last played", error)).finally(() => {
    ready = true;
    listeners.forEach((notify) => notify());
  });
  return loading;
}

function record(id: number) {
  if (id === saved) return;
  saved = id; // in read-only mode the backend keeps the old value; the session still remembers this one
  backend.setLastPlayed(id).then((r) => {
    if (r?.error) console.warn("decky-xess: last played", r.error);
  }, (error) => console.warn("decky-xess: last played", error));
}

export function followRunning(started = false) {
  void loadSaved();
  const running = runningAppId();
  if (running !== null) record(running);
  const next = observe(selection, running, started);
  const same = next.running === selection.running && next.manual === selection.manual && next.last === selection.last;
  if (!same) publish(next);
}

/** Without the plugin's own record, Steam's most recently played installed game becomes the last game. */
export function followSteamHistory(games: { appid: number }[]) {
  if (!ready || saved !== null || selection.last !== null || !games.length) return;
  const id = steamLastPlayed(games.map((g) => g.appid), appOverview());
  if (id !== null) publish(restore(selection, id));
}

export function chooseGame(id: number | null): boolean {
  if (operations.snapshot().busy) return false;
  followRunning();
  publish(choose(selection, id));
  return true;
}

export function currentSubject() {
  return subject(selection);
}

export function currentGame() {
  return subject(selection).appId;
}

function subscribe(notify: () => void) {
  listeners.add(notify);
  return () => { listeners.delete(notify); };
}

const snapshot = () => selection;
const readiness = () => ready;

export function useSubject(games: { appid: number; name: string }[] = []) {
  const current = useSyncExternalStore(subscribe, snapshot);
  const isReady = useSyncExternalStore(subscribe, readiness);
  const visible = useQuickAccessVisible();
  useEffect(() => { followRunning(); }, [visible]);
  useEffect(() => followSteamHistory(games), [games, isReady]);
  const { appId, badge } = subject(current);
  const runningName = runningTitle(current.running, games);
  const name = appId === null ? null
    : (appId === current.running ? runningName : null) ?? games.find((g) => g.appid === appId)?.name ?? null;
  return { appId, badge, name, runningId: current.running, runningName, ready: isReady, choose: chooseGame };
}

/** For tests only. */
export function resetSubject() {
  selection = idle;
  ready = false;
  loading = undefined;
  saved = null;
  announced.clear();
}
