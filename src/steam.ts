import { Router } from "@decky/ui";

export interface Unregisterable {
  unregister(): void;
}

/** The game in front, if any (Steam's running app). */
export function runningAppId(): number | null {
  const app = Router.MainRunningApp;
  if (!app) return null;
  const id = parseInt(String(app.appid), 10);
  return Number.isFinite(id) && id > 0 ? id : null;
}

export function runningAppName(): string | null {
  return Router.MainRunningApp?.display_name ?? null;
}

/** A game's launch options as Steam has them; null when Steam does not answer. fresh: ask Steam, not its cache. */
export function readLaunchOptions(appId: number, timeoutMs = 3000, fresh = false): Promise<string | null> {
  const cached = fresh ? null : window.appDetailsStore?.GetAppDetails?.(appId);
  if (cached && typeof cached.strLaunchOptions === "string") {
    return Promise.resolve(cached.strLaunchOptions);
  }
  return new Promise((resolve) => {
    let done = false;
    let reg: Unregisterable | undefined;
    const finish = (v: string | null) => {
      if (done) return;
      done = true;
      reg?.unregister();
      resolve(v);
    };
    reg = SteamClient.Apps.RegisterForAppDetails(appId, (details) => {
      if (details && typeof details.strLaunchOptions === "string") finish(details.strLaunchOptions);
    });
    if (done) reg.unregister();
    setTimeout(() => finish(null), timeoutMs);
  });
}

/** Calls back when any game starts or stops. */
export function onAppLifetime(cb: (appId: number, running: boolean) => void): Unregisterable {
  return SteamClient.GameSessions.RegisterForAppLifetimeNotifications((n) => cb(n.unAppID, n.bRunning));
}

/** Writes a game's launch options and reads them back from Steam. */
export async function writeLaunchOptions(appId: number, options: string): Promise<string | null> {
  SteamClient.Apps.SetAppLaunchOptions(appId, options);
  await new Promise((r) => setTimeout(r, 500));
  return readLaunchOptions(appId, 3000, true);
}

/** The compatibility tool Steam has set for a game (internal name, "" for Steam's default); null when Steam does not answer. */
export function readCompatTool(appId: number, timeoutMs = 3000): Promise<string | null> {
  return new Promise((resolve) => {
    let done = false;
    let reg: Unregisterable | undefined;
    const finish = (v: string | null) => {
      if (done) return;
      done = true;
      reg?.unregister();
      resolve(v);
    };
    reg = SteamClient.Apps.RegisterForAppDetails(appId, (details) => {
      if (details && typeof details.strCompatToolName === "string") finish(details.strCompatToolName);
    });
    if (done) reg.unregister();
    setTimeout(() => finish(null), timeoutMs);
  });
}

/** Sets a game's compatibility tool with Steam's own call and reads it back. */
export async function writeCompatTool(appId: number, toolName: string): Promise<string | null> {
  SteamClient.Apps.SpecifyCompatTool(appId, toolName);
  await new Promise((r) => setTimeout(r, 800));
  return readCompatTool(appId);
}
