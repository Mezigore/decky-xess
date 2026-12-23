import { readFields } from "./appDetails";
import { noteLifetime, steamId } from "./subject";

export { runningAppId, runningTitle } from "./subject";

export interface Unregisterable {
  unregister(): void;
}

/** One fresh registration for the panel and for changes that need both fields. */
export function readAppDetails(appId: number, timeoutMs = 3000, need: "both" | "options" | "tool" = "both") {
  return readFields((receive) => SteamClient.Apps.RegisterForAppDetails(appId, receive), timeoutMs, need);
}

/** A game's launch options as Steam has them; null when Steam does not answer. fresh: ask Steam, not its cache. */
export function readLaunchOptions(appId: number, timeoutMs = 3000, fresh = false): Promise<string | null> {
  const cached = fresh ? null : window.appDetailsStore?.GetAppDetails?.(appId);
  if (cached && typeof cached.strLaunchOptions === "string") {
    return Promise.resolve(cached.strLaunchOptions);
  }
  return readAppDetails(appId, timeoutMs, "options").then((fields) => fields.options);
}

/** Calls back when any game starts or stops. */
export function onAppLifetime(cb: (appId: number, running: boolean) => void): Unregisterable {
  return SteamClient.GameSessions.RegisterForAppLifetimeNotifications((n) => {
    if (!steamId({ appid: n.unAppID })) return;
    noteLifetime(n.unAppID, n.bRunning);
    cb(n.unAppID, n.bRunning);
  });
}

/** Writes a game's launch options and reads them back from Steam. */
export async function writeLaunchOptions(appId: number, options: string): Promise<string | null> {
  SteamClient.Apps.SetAppLaunchOptions(appId, options);
  await new Promise((r) => setTimeout(r, 500));
  return readLaunchOptions(appId, 3000, true);
}

/** The compatibility tool Steam has set for a game (internal name, "" for Steam's default); null when Steam does not answer. */
export function readCompatTool(appId: number, timeoutMs = 3000): Promise<string | null> {
  return readAppDetails(appId, timeoutMs, "tool").then((fields) => fields.tool);
}

/** Sets a game's compatibility tool with Steam's own call and reads it back. */
export async function writeCompatTool(appId: number, toolName: string): Promise<string | null> {
  SteamClient.Apps.SpecifyCompatTool(appId, toolName);
  await new Promise((r) => setTimeout(r, 800));
  return readCompatTool(appId);
}
