// Adapted from decky-atlas8's tools/preview (BSD-3-Clause, see LICENSE).
// Copyright (c) 2026, David Melikidze; Original Copyright (c) 2022-2024, Steam Deck Homebrew.
//
// The host page: Steam's globals and Decky's loader around the exact release bundle (dist/index.js). Only this file
// and the mocks go through esbuild. ?s=<scenario> picks the situation, #<path> the page ("qam" or a route).
import { createRoot, Root } from 'react-dom/client';
import * as React from 'react';
import * as JSX from 'react/jsx-runtime';
import * as UI from './mock-ui';
import { loader, routes, listeners } from './mock-api';
import { fixtures, scenarios } from './scenarios';

declare global {
  interface Window {
    preview: {
      scenario: string; page: string; calls: unknown[][]; toasts: unknown[]; navigation: unknown[][];
      modals: { Close(): void }[]; rpcMethods: string[]; missing: string[]; releaseCards(): void;
      showPage(path: string): void; start(appid: number): void; stop(appid: number): void;
      dispose(): { routes: number; listeners: number; lifetime: number; appDetails: number };
    };
    SteamUIStore: { MainRunningApp: { appid: string; display_name: string } | null; RunningApps: unknown[] };
    [key: string]: any;
  }
}

const params = new URLSearchParams(location.search);
const name = params.get('s') ?? 's1';
const scenario = scenarios[name];
if (!scenario) throw new Error(`Preview: unknown scenario ${name}`);

const chrome = `.chrome { position:fixed; left:0; right:0; z-index:9; background:#0e141bf0; color:#8b929a;
  font:12px sans-serif; display:flex; align-items:center; padding:0 16px; box-sizing:border-box }
.top { top:0; height:40px } .bottom { bottom:0; height:42px; justify-content:flex-end; gap:24px }`;
document.head.insertAdjacentHTML('beforeend', `<style>
body { margin:0; background:#0e141b; color:white; font-family:"Motiva Sans", Arial, sans-serif }
${UI.steamBaseCss}${chrome}
.qam { width:300px; background:#23262e }</style>`);

const lifetime = new Set<(n: { unAppID: number; bRunning: boolean; nInstanceID: number }) => void>();
const subscriptions = { appDetails: 0 };
const nameOf = (appid: number) => fixtures.games.find(g => g.appid === appid)?.name ?? `Game ${appid}`;

function setRunning(appid: number | null) {
  const app = appid === null ? null : { appid: String(appid), display_name: nameOf(appid) };
  UI.Router.MainRunningApp = app;
  UI.Router.RunningApps = app ? [app] : [];
  window.SteamUIStore.MainRunningApp = app;
  window.SteamUIStore.RunningApps = app ? [app] : [];
}

const SteamClient = {
  Apps: {
    RegisterForAppDetails(appid: number, receive: (details: Record<string, unknown>) => void) {
      ++subscriptions.appDetails;
      let live = true;
      const report = fixtures.reports;
      const known = Object.values(report).find(r => r.appid === appid) as Record<string, any> | undefined;
      setTimeout(() => live && receive({ unAppID: appid, strLaunchOptions: known?.launch_options ?? '',
        strCompatToolName: known?.compat_tool ?? '' }), 5);
      return { unregister() { if (live) --subscriptions.appDetails; live = false; } };
    },
    SetAppLaunchOptions(appid: number, options: string) { window.preview.calls.push(['SteamClient.SetAppLaunchOptions', appid, options]); },
    SpecifyCompatTool(appid: number, tool: string) { window.preview.calls.push(['SteamClient.SpecifyCompatTool', appid, tool]); },
  },
  GameSessions: {
    RegisterForAppLifetimeNotifications(cb: (n: { unAppID: number; bRunning: boolean; nInstanceID: number }) => void) {
      lifetime.add(cb);
      return { unregister() { lifetime.delete(cb); } };
    },
  },
};

// Report access to a @decky/ui member without a stand-in once, as a console error (which fails the preview).
const DFL = new Proxy(UI as Record<string, unknown>, {
  get(target, key) {
    if (typeof key === 'string' && !(key in target) && key !== 'then' && !window.preview.missing.includes(key)) {
      window.preview.missing.push(key);
      console.error(`Preview: no stand-in for @decky/ui ${key}`);
    }
    return target[key as string];
  },
});

window.preview = {
  scenario: name, page: '', calls: [], toasts: [], navigation: [], modals: [], rpcMethods: [], missing: [],
  releaseCards() {},
  showPage() { throw new Error('Preview: the plugin has not loaded'); },
  start(appid) { setRunning(appid); lifetime.forEach(cb => cb({ unAppID: appid, bRunning: true, nInstanceID: 1 })); },
  stop(appid) { setRunning(null); lifetime.forEach(cb => cb({ unAppID: appid, bRunning: false, nInstanceID: 1 })); },
  dispose() { throw new Error('Preview: the plugin has not loaded'); },
};
window.SteamUIStore = { MainRunningApp: null, RunningApps: [] };
// Steam's app overviews: only the time last played matters to the plugin.
window.appStore = { GetAppOverviewByAppID: (appid: number) =>
  ({ appid, display_name: nameOf(appid), rt_last_time_played: scenario.steamPlayed?.[appid] ?? 0 }) };
setRunning(scenario.running);
// Run the release bundle with frozen JSX, as Decky's React 19 does.
Object.assign(window, { SP_REACT: React, SP_JSX: Object.freeze({ ...JSX }), DFL, SteamClient,
  __DECKY_SECRET_INTERNALS_DO_NOT_USE_OR_YOU_WILL_BE_FIRED_deckyLoaderAPIInit: loader(scenario) });

const release = new URL('/dist/index.js', location.href);
void import(release.href).then(async ({ default: init }) => {
  const plugin = init();
  let root: Root = createRoot(document.getElementById('root')!);
  window.preview.showPage = (path: string) => {
    window.preview.modals.splice(0).forEach(m => m.Close());
    // Decky mounts the panel again each time Quick Access opens, and a route on navigation.
    root.unmount();
    root = createRoot(document.getElementById('root')!);
    window.preview.page = path;
    const Page = routes.get(path) as React.FC | undefined;
    if (path !== 'qam' && !Page) throw new Error(`Preview: no route ${path}`);
    root.render(path === 'qam' ? <div className="qam">{plugin.titleView}{plugin.content}</div> : <>
      <Page />
      <div className="chrome top">Steam header · 40 px</div>
      <div className="chrome bottom"><span>Ⓐ Select</span><span>Ⓑ Back</span><span>footer · 42 px</span></div>
    </>);
  };
  window.preview.dispose = () => {
    root.unmount();
    plugin.onDismount();
    return { routes: routes.size, listeners: listeners.size, lifetime: lifetime.size, appDetails: subscriptions.appDetails };
  };
  window.preview.showPage(location.hash.slice(1) || 'qam');
});
