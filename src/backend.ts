import { callable } from "@decky/api";

export interface GameEntry {
  appid: number;
  name: string;
  proton: string | null;
  has_prefix: boolean;
}

export interface DllInfo {
  family: "xess" | "dlss" | "fsr";
  name: string;
  what: string;
  path: string;
  version: string | null;
  product_version: string | null;
}

export interface Mesa {
  version: string;
  series: string;
  devel: boolean;
  git: string | null;
}

export interface IcdInfo {
  json: string;
  exists: boolean;
  library: string | null;
  library_exists: boolean;
  arch: string | null;
  kind: string;
}

export interface LastRun {
  status: "never" | "xmx" | "xmx_other" | "no_canary" | "compile_failed" | "unchanged";
  text: string;
  start_text: string | null;
  canary_text: string | null;
  hook_log: string | null;
  hook_last: string | null;
  journal: string[];
}

export interface GameSettings {
  xmx: boolean;
  fg: number;
  xess_latest: boolean;
}

export interface Report {
  error?: string;
  appid: number;
  found: boolean;
  home?: string;
  name?: string;
  running?: boolean;
  launch_options: string;
  proton?: { version?: string; dir?: string; name?: string; configured?: string | null };
  files?: { dlls: DllInfo[]; anticheat: { name: string; path: string }[]; optiscaler: string[] };
  xess_latest?: { allowed: boolean; reason: string; version: string | null };
  package?: {
    dir: string | null;
    present: boolean;
    ready: boolean;
    missing: string[];
    compiler: boolean;
    xess_sdk: string | null;
    version: string | null;
    managed: boolean;
    source?: string | null;
    pinned: string;
  };
  gpu?: { card: string; device: string; generation: string | null } | null;
  driver?: {
    source: string;
    icds: string[];
    icd: IcdInfo | null;
    mesa: Mesa | null;
    session_source: string;
    session_layer: boolean;
  };
  support?: { ok: boolean | null; route: string; reason: string; note?: string };
  route?: "plugin" | "manual" | "none";
  manual_script?: string | null;
  options_problems?: string[];
  proton_files?: {
    name: string;
    igdext: "shim" | "stock" | "none";
    stock_backup: boolean;
    hook: "ours" | "other" | "user" | "none";
    hook_package: string | null;
  } | null;
  prefix_files?: { ready: boolean; shim: boolean; controllib: "package" | "other" | "none" } | null;
  settings?: GameSettings;
  last_run?: LastRun;
}

export interface PluginSettings {
  dev_writes: boolean;
  error?: string;
}

export const listGames = callable<[], GameEntry[] | { error: string }>("list_games");
export const gameReport = callable<[appid: number, launchOptions: string, running: boolean], Report>("game_report");
export const getPluginSettings = callable<[], PluginSettings>("get_plugin_settings");
export const setDevWrites = callable<[on: boolean], PluginSettings>("set_dev_writes");

export interface Result {
  error?: string;
}

export interface EnableResult extends Result {
  options: string;
  changed: boolean;
  notes: string[];
}

export interface DisableResult extends Result {
  options: string;
  changed: boolean;
}

export interface ConfirmResult extends Result {
  ok: boolean;
  expected: string | null;
  read_back: string;
}

export interface SetupResult extends Result {
  dir: string;
  fetched: string[];
}

export interface RemoveResult extends Result {
  log: string[];
}

export const setupPackage = callable<[], SetupResult>("setup_package");
export const removePackage = callable<[], RemoveResult>("remove_package");
export const enableGame = callable<
  [appid: number, launchOptions: string, settings: Partial<GameSettings>, running: boolean],
  EnableResult
>("enable_game");
export const disableGame = callable<[appid: number, launchOptions: string, running: boolean], DisableResult>(
  "disable_game",
);
export const confirmOptions = callable<[appid: number, readBack: string], ConfirmResult>("confirm_options");
export const updateGameSettings = callable<
  [appid: number, settings: Partial<GameSettings>, launchOptions: string],
  GameSettings & Result
>("update_game_settings");
