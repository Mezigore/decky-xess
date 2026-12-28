import { callable } from "@decky/api";

import { legacyCard, legacyOverview } from "./panel";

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
  in_exe?: boolean;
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

/** The upscaler OptiScaler created in place of XeSS ("fsr22", "FSR 2.2"); reason: bridge (DirectX 11 without the
 *  bridge), bridge_failed, libxess, init, or null when its log doesn't say */
export interface Fallback { name: string; label: string; reason: string | null }

export interface LastRun {
  used?: boolean;
  status: "never" | "xmx" | "xmx_other" | "no_canary" | "compile_failed" | "unchanged" | "refused" | "not_used" | "dlss_hidden"
    | "fallback";
  fallback?: Fallback | null;
  /** raw diagnostic detail only, never player copy */
  text: string;
  start_text: string | null;
  canary_text: string | null;
  hook_log: string | null;
  hook_last: string | null;
  journal: string[];
  /** the launch helper's record ("refused: <reason>") */
  result?: string | null;
}

// --- the five checks (design spec §6) -------------------------------------------------------------------------------

export type Seconds = number;
export type CheckId = "driver" | "xmx" | "proton" | "upscaler" | "run";
export type Mark = "pass" | "fail" | "neutral" | "pending";
export type Applies = "now" | "next_launch" | "restart";
export type ComponentId = "package" | "igc" | "sdk" | "optiscaler" | "optipatcher" | "bridge" | "ffx";
export type Fix = "refresh" | "drivers" | "default_driver" | "use_main" | "restart" | "enable_xmx"
  | "experimental" | "repair_proton" | "retry_options" | "review_options" | "choose_exe"
  | "enable_replacement" | "disable_replacement" | "repair_replacement" | "disable_fg"
  | "review_spoof" | "diagnostics" | `repair:${ComponentId}`;
export interface ChecklistRow {
  id: CheckId;
  state: Mark;
  /** player copy from §2, no raw logs or paths; "{hangTime}" and "{endTime}" are formatted by formatTimes */
  text: string;
  /** second evidence / changed-since-run line(s), "\n" between lines; never another CTA */
  detail: string | null;
  /** finite IDs the frontend maps to §2 labels and existing flows */
  action: Fix | null;
}
export interface Tile {
  appid: number;
  primary: CheckId;
  /** exactly checklist[primary].state, looked up by id */
  state: Mark;
  /** single short projection, reused by Quick Access */
  compact: string;
  /** Not in the design spec: the times "{hangTime}" and "{endTime}" in compact stand for (a card has no run record);
   *  only when compact names them. */
  times?: TokenTimes;
}
export type TokenTimes = { hangTime?: Seconds | null; endTime?: Seconds | null };
export type Api = "dx11" | "dx12";
/** bounded timeout + reset; lines=[] outside details */
export type GpuHang = { time: Seconds; lines: string[] };
export interface RunEvidence {
  start: Seconds | null;
  /** exit, NOT result collection */
  end: Seconds | null;
  /** existing saved result/check time */
  time: Seconds | null;
  /** frozen at start */
  driver: ObservedDriver | null;
  planned_api: Api | "dx11+dx12" | null;
  /** observed, from this run only */
  api: Api | null;
  gpu_check: "matched" | "clear" | "unavailable" | "ambiguous" | "not_checked";
  /** non-null iff matched; does not replace status */
  gpu_hang: GpuHang | null;
  /** {name:"fsr22",label:"FSR 2.2",reason:"bridge"} */
  fallback: Fallback | null;
  /** true = positive feature evidence, null = not observable */
  used: boolean | null;
}
export type CompletedRun = Omit<LastRun, "fallback" | "used"> & RunEvidence;
/** The toast for one run: "{hangTime}" in the title is formatted by formatTimes. Not in the design spec: the
 *  backend writes it from the same facts as the Last run check. */
export interface RunNotice { title: string; body: string; critical: boolean }
export type RunReply = Omit<RunResult, "status" | "used" | "fallback" | "error"> & RunEvidence & {
  /** includes "fallback"; no mutually exclusive "hang" status */
  status: LastRun["status"];
  /** exact same eligibility rule as action=use_main at exit */
  offer_main: boolean;
  notice: RunNotice | null;
  /** the start record of this run was found (false: Steam's start was missed, nothing invented) */
  bound?: boolean;
  /** a late answer for an older run: not saved, a newer run's record stays */
  stale?: boolean;
};
export type FoundReport = Omit<Report, "summary" | "last_run" | "card" | "launch_options" | "pending_options"> & {
  found: true;
  launch_options: string | null;
  checked_at: Seconds;
  /** this Steam lifetime only; never last_run.start */
  running_since: Seconds | null;
  /** driver, xmx, proton, upscaler, run */
  checklist: ChecklistRow[];
  card: Tile & Pick<GameCard, "inputs">;
  /** never overwritten by provisional live checks */
  last_run: CompletedRun;
  pending_options: { kind: "on" | "off"; expected: string; owner: "driver" | "wrapper" } | null;
};
export type GameReply = FoundReport | { appid: number; found: false; error: string };

export interface GameSettings {
  xmx: boolean;
  fg: number;
  xess_latest: boolean;
  inject: boolean;
  inject_dir: string;
  inject_exe: string;
  optipatcher: boolean;
  overlay: boolean;
  spoof: boolean;
  fsr_xess: boolean;
  install_path: string;
}

export interface Report {
  error?: string;
  appid: number;
  found: boolean;
  home?: string;
  name?: string;
  install_path?: string;
  running?: boolean;
  launch_options: string;
  /** owner: whose unconfirmed Steam edit it is (the launch wrapper's, or a driver choice's) */
  pending_options?: { kind: "on" | "off"; expected: string; owner: "driver" | "wrapper" } | null;
  compat?: { previous: string; previous_name: string; set: string; set_name?: string } | null;
  proton?: { version?: string; dir?: string; name?: string; configured?: string | null };
  files?: { dlls: DllInfo[]; anticheat: { name: string; path: string }[]; optiscaler: string[] };
  xess_latest?: { allowed: boolean; reason: string; version: string | null };
  xess_target?: string;
  xess_needs_dx12?: boolean;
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
    /** the missing files of the compiler and the XeSS SDK: the same sets as Installed's igc and sdk */
    parts?: { igc: string[]; sdk: string[] };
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
  global?: GlobalState;
  injection?: Injection;
  has_dlss_fsr?: boolean;
  has_fsr?: boolean;
  proton_hides_intel?: boolean;
  has_xess?: boolean;
  /** The views' compatibility summary from the leading check (panel.legacyReport); not on the wire. */
  summary?: { state: "ready" | "active" | "blocked" | "failed" | "none" | "unverified"; text: string; hint?: string };
  launch_block?: { reason: string; tip: string; action?: "restart" | "experimental"; owner?: CheckId } | null;
  /** On the wire (FoundReport); kept here for the views until they read GameReply. */
  checklist?: ChecklistRow[];
  tile?: Tile;
  running_since?: Seconds | null;
  checked_at?: Seconds;
  fg?: { route: "xess" | "fsr" | null; single?: boolean; text: string };
  /** The views' compatibility card from the Tile (panel.legacyCard): the Quick Access header's chip and value line. */
  card?: GameCard;
}

/** The views' compatibility card states (panel.legacyCard maps a Tile's mark to them). */
export type CardState = "verified" | "ready" | "unverified" | "failed" | "wont_start" | "off" | "none";

/** The views' compatibility card (panel.legacyCard); the wire has Tile & {inputs}. */
export interface GameCard {
  appid: number;
  state: CardState;
  /** VERIFIED, READY, NOT VERIFIED, FAILED, WON'T START, OFF, NO XESS PATH */
  chip: string;
  /** the Tile's compact line, times formatted */
  path: string;
  /** always empty: the checklist has the facts */
  facts: string[];
  inputs: {
    /** the game's own XeSS ("2.0.1"; "unknown" when unread), null without */
    xess: string | null;
    dlss: boolean;
    /** the newest FSR upscaler ("3.1", "2.2"), true when its version is unread, false without */
    fsr: string | boolean;
    fg: "xess" | "fsr" | null;
  };
}

export interface OverviewEntry<C> {
  appid: number;
  name: string;
  library: "internal" | "external";
  plugin: { xmx: boolean; inject: boolean; fg: number; fsr_xess: boolean; overlay: boolean };
  /** the plugin set this game's Proton and keeps the previous one */
  compat_record: boolean;
  /** the plugin's check after the last run */
  last: { status: LastRun["status"]; time: number } | null;
  last_played: boolean;
  /** the card from a report that is still valid, else null: ask gameCard */
  card: C | null;
}
/** The wire's entry: a Tile with the game's inputs. */
export type TileCard = Tile & Pick<GameCard, "inputs">;
export type TileOverview = OverviewEntry<TileCard>;
export type TileResult = TileCard | { appid?: number; error: string };
/** The views' compatibility entry (panel.legacyOverview). */
export type GameOverview = OverviewEntry<GameCard>;
export type CardResult = GameCard | { appid?: number; error: string };

export interface PluginSettings {
  read_only: boolean;
  last_played?: number;
  error?: string;
}

export const listGames = callable<[], GameEntry[] | { error: string }>("list_games");
/** Fast: Steam's manifests and the plugin's own files only, no game folder. Last played first, then games the
 *  plugin knows, then by name. Cards are Tiles. */
export const gamesOverviewTiles = callable<[], TileOverview[] | { error: string }>("games_overview");
/** One game's Tile; one folder scan when no valid report is cached. Without launch options the backend uses the
 *  ones the plugin last confirmed (pass Steam's to be exact); then a driver set in Steam by hand isn't named. */
export const gameTile = callable<[appid: number, launchOptions?: string | null, compatTool?: string | null], TileResult>(
  "game_card",
);
/** Compatibility for the current views: gamesOverviewTiles and gameTile with the old GameCard. */
export const gamesOverview = async () => legacyOverview(await gamesOverviewTiles());
export const gameCard = async (appid: number, launchOptions?: string | null, compatTool?: string | null) =>
  legacyCard(await gameTile(appid, launchOptions, compatTool));
/** launchOptions: Steam's, null when Steam did not answer (never "" for that). */
export const gameReport = callable<
  [appid: number, launchOptions: string | null, running: boolean, compatTool: string | null,
    choice?: ExeChoice | { details: true }],
  GameReply
>("game_report");
export const rememberCompatTool = callable<[appid: number, previous: string, current: string], Result>(
  "remember_compat_tool",
);
export const forgetCompatTool = callable<[appid: number], Result>("forget_compat_tool");
export const getPluginSettings = callable<[], PluginSettings>("get_plugin_settings");
export const setLastPlayed = callable<[appid: number], Result>("set_last_played");
export const setReadOnly = callable<[on: boolean], PluginSettings>("set_read_only");
export const setOverlay = callable<[appid: number, launchOptions: string, on: boolean], EnableResult>("set_overlay");
export const setFrameGeneration = callable<[appid: number, launchOptions: string, fg: number], EnableResult>(
  "set_frame_generation",
);

export interface Result {
  error?: string;
}

export interface EnableResult extends Result {
  options: string;
  changed: boolean;
  notes: string[];
  compat_restore?: string;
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

export const setupPackage = callable<[], SetupResult>("setup_package");
export const enableGame = callable<
  [appid: number, launchOptions: string, settings: Partial<GameSettings>, running: boolean, compatTool: string],
  EnableResult
>("enable_game");
export const disableGame = callable<[appid: number, launchOptions: string, running: boolean], DisableResult>(
  "disable_game",
);
export const confirmOptions = callable<[appid: number, readBack: string], ConfirmResult>("confirm_options");
export const retryPending = callable<[appid: number, currentOptions: string], DisableResult>("retry_pending");
export const updateGameSettings = callable<
  [appid: number, settings: Partial<GameSettings>, launchOptions: string],
  GameSettings & Result
>("update_game_settings");

export interface Tools {
  optiscaler: string | null;
  optiscaler_version: string;
  optipatcher: string | null;
  optipatcher_version: string;
  libxess: string | null;
}

export interface DriverChoice {
  kind: "system" | "icd" | "package";
  icd: string | null;
  label: string;
  path: string;
  mesa: string | null;
  supported: boolean;
}

export interface GlobalState {
  config: {
    enabled: boolean; pkg: string | null; driver: { kind: string; icd: string | null }; driver_saved?: boolean;
    xess_latest?: boolean;
  };
  check: { ok: boolean | null; reason: string; time: number; driver_only?: boolean } | null;
  active: boolean;
  installed: boolean;
  /** XMX off, a saved default driver other than the system's: the session gets that driver alone */
  driver_only?: boolean;
  /** layer and driver deltas */
  restart_needed: boolean;
  /** the driver delta alone */
  driver_restart_needed?: boolean;
}

export interface GlobalStatus extends GlobalState, Result {
  /** the earlier panel's list; drivers come from driverChoices */
  choices: DriverChoice[];
  defaults: Defaults;
  tools: Tools;
  package: {
    present: boolean; ready: boolean; version: string | null; dir: string | null;
    /** the release the plugin installs; outdated: an older one is in use */
    pinned: string; outdated: boolean;
  };
}

export type ReadResult<T> = T | { error: string };
export type DriverId = "system" | "stable" | "main";
export type ObservedDriver = { id: DriverId | "custom"; mesa: string | null };
export type GameChoice = DriverId | "default";
export interface Option {
  id: DriverId;
  mesa: string | null;          // measured; null for absent
  source: string;               // Bazzite / xess-xmx-linux / ~/mesa-main-c3d4571
  available: boolean;
  xmx: boolean | null;          // true supported / false incompatible / null unknown
  reason: string | null;        // short explanation if missing, unsupported or unknown
}
export interface Defaults {
  selected: DriverId | "custom"; // saved target, main for new setup
  saved: boolean;               // false for a first-use proposal, before user consent
  active: ObservedDriver | null; // actual Steam session, not the saved target
  restart_needed: boolean;      // driver delta only, not an unrelated layer delta
}
export interface DriverPicker {
  choices: Option[];            // system, stable, main; unique stable IDs
  defaults: Defaults;
  game: null | {
    appid: number;
    selected: GameChoice | "custom" | null; // null only if unread/ambiguous
    owner: "inherited" | "plugin" | "steam" | "unknown";
    effective: ObservedDriver | null;      // resolved with current session and Steam options
    blocked: string | null;                // unsafe edit reason, not a stale client lock
  };
}
export type EditReply = ReadResult<{ options: string; changed: boolean }>;

/** driverChoices(null, null) for all games; for a game, Steam's current launch options (null: Steam didn't answer). */
export const driverChoices = callable<[appid: number | null, launchOptions: string | null], ReadResult<DriverPicker>>(
  "driver_choices",
);
/** A Steam launch-option edit (VK_DRIVER_FILES before %command%, no launch wrapper): write the options, read them
 *  back and confirmOptions, as for the wrapper's edits. replaceManual: consent to replace or remove a driver set in
 *  Steam, for exactly this launchOptions. */
export const setGameDriver = callable<
  [appid: number, choice: GameChoice, launchOptions: string, replaceManual: boolean, running: boolean], EditReply
>("set_game_driver");

export interface Candidate { dir: string; exe: string; stamp: string }
export interface ExeChoice { exe_dir: string; exe: string; stamp: string }
export interface InjectOptions extends ExeChoice { optipatcher: boolean; spoof?: boolean; compat_tool: string }

export interface Injection {
  tools: Tools;
  candidates: Candidate[];
  selected: Candidate | null;
  plan: {
    exe: string; api: "dx11" | "dx12" | "dx11+dx12"; api_text: string; dx11: boolean; profile: boolean; note: string | null;
    fakenvapi: boolean; spoof: boolean;
  } | null;
  dir: string | null;
  optipatcher_listed: boolean;
  other: string[];
  /** xess-xmx-linux's D3D11 bridge is in the injected folder */
  bridge?: boolean;
  log: { log: string | null; lines: string[]; xess: boolean };
}

export interface LaunchCheck extends Result {
  appid: number;
  name?: string;
  expects: boolean;
  problems: string[];
  refused?: boolean;
}

export interface RunResult extends Result {
  appid: number;
  name?: string;
  expects: boolean;
  first_after_change: boolean;
  status?: string;
  text?: string;
  used?: boolean;
  fallback?: Fallback | null;
  optiscaler?: { log: string | null; lines: string[]; xess: boolean };
}

export const setupTools = callable<[], Tools & Result>("setup_tools");
export const checkInject = callable<[appid: number, launchOptions: string, opts: InjectOptions], Result>("check_inject");
export const reconfigureInject = callable<
  [appid: number, opts: InjectOptions & { launch_options: string }], Result
>("reconfigure_inject");
export const enableInject = callable<
  [appid: number, launchOptions: string, opts: InjectOptions, running: boolean],
  EnableResult
>("enable_inject");
export const disableInject = callable<[appid: number, launchOptions: string, running: boolean, currentTool: string], EnableResult>(
  "disable_inject",
);
export const globalStatus = callable<[], GlobalStatus>("global_status");
export interface GlobalChange extends Result {
  ok?: boolean;
  restart_needed?: boolean;
  steps?: { step: string; ok: boolean; detail: string }[];
  shim?: { notes: string[]; protons?: number; prefixes?: number; waiting?: string[] };
  status?: GlobalState["check"];
  log?: string[];
}

/** choice: a driver ID saved as the default for all games, the earlier panel's {kind, icd}, or {} to keep the saved one */
export const globalEnable = callable<[choice: DriverId | { kind?: string; icd?: string | null }], GlobalChange>(
  "global_enable",
);
/** The default driver for all games, from the next Game Mode start; works with XMX on or off. */
export const setDefaultDriver = callable<[choice: DriverId], GlobalChange>("set_default_driver");
export const globalDisable = callable<[], GlobalChange>("global_disable");
export const restartGameMode = callable<[], Result & { ok?: boolean }>("restart_game_mode");
/** At Steam's start: the early warning, and the run's start record keyed by appid + since. */
export const launchCheck = callable<[appid: number, launchOptions: string | null, since: Seconds], LaunchCheck>(
  "launch_check",
);
/** At Steam's exit: the result of the run that started at since (end: the exit, taken before this call). */
export const runResult = callable<[appid: number, since: Seconds, end: Seconds], ReadResult<RunReply>>("run_result");

export interface UninstalledGame {
  appid: number;
  name: string;
  folder: string | null;
  plugin_files: string[];
}

export const listUninstalled = callable<[], UninstalledGame[] | Result>("uninstalled_games");
export const leftoverSize = callable<[appid: number], Result & { folder: string | null; folder_size: number }>(
  "leftover_size",
);
export interface SteamRestore {
  options_reset: string | null;
  compat_reset: string | null;
}

export const forgetUninstalled = callable<
  [appid: number, removeFolder: boolean, currentOptions: string, currentTool: string],
  Result & SteamRestore & { appid: number; done: boolean; log: string[] }
>("forget_uninstalled");

export interface Dependent {
  appid: number;
  name: string;
  needs: ("inject" | "fg" | "fsr_xess")[];
}
export const dependents = callable<[what: "global" | `xmx:${number}`], Dependent[] | { error: string }>("dependents");

export interface SteamValues {
  options?: string | null;
  tool?: string | null;
}
export interface GameRestore extends Partial<SteamRestore> {
  step: "game";
  appid: number;
  name: string;
  updated: number | null;
  needs_options: boolean;
  needs_tool: boolean;
}
export type RemovalStep = GameRestore | { step: "global_off" | "remove_package" | "remove_tools" };
/** onlyAppid: Remove changes for this game: its Steam restore only, no global, package or tool steps; Steam values
 *  of another game are refused. Pass the same ID to removeEverythingFinish. */
export const removeEverythingPlan = callable<
  [current?: Record<string, SteamValues>, onlyAppid?: number], { steps: RemovalStep[] } | { error: string }
>("remove_everything_plan");
export const removeEverythingFinish = callable<
  [confirmed: Record<string, SteamValues & { updated: number | null }>, onlyAppid?: number],
  Result & {
    ok?: boolean; left?: number[]; log?: string[]; global_change?: GlobalChange; restart_needed?: boolean;
    /** onlyAppid: what stayed (a file changed since, a Proton another game or Game Mode uses); any entry means the
     *  removal is partial */
    kept?: string[];
  }
>("remove_everything_finish");

// --- Installed: inventory and undo (design spec §4, §6) --------------------------------------------------------------

export type DiskState = "installed" | "incomplete" | "missing" | "absent" | "optional" | "external";
export type RemovalUnit = "package" | "optiscaler" | "optipatcher" | "ffx";
export interface Component {
  id: ComponentId;
  /** actual version or explicitly labeled bundled provenance ("Bundled · 20261226"); "Unknown" when unrecorded */
  version: string | null;
  /** measured logical bytes of owned files, each file once; null absent or unreadable */
  bytes: number | null;
  state: DiskState;
  /** home-shortened */
  path: string | null;
  /** missing items, source or reason; "\n" between lines */
  detail: string | null;
  /** false for external / unavailable; absent + true => Install */
  repair: boolean;
  removal: null | { unit: RemovalUnit; blocked: string | null };
  /** Not in the design spec: the pinned release when an older one is in use (repairComponent runs the update): an
   *  Update button. Only on "package". */
  update: string | null;
}
export interface FileChange {
  area: "game" | "prefix" | "proton" | "session" | "helper" | "download";
  /** relative to area root for game, home-shortened elsewhere */
  path: string;
  kind: "added" | "replaced" | "generated" | "required";
  state: "present" | "missing" | "modified" | "unreadable";
  backup: string | null;
  shared: boolean;
}
export interface SteamChange {
  /** exact options or Proton display name; "" is a real empty value (for Proton: Steam's default) */
  before: string | null;
  now: string | null;
  pending: string | null;
  state: "unchanged" | "applied" | "pending" | "manual" | "modified" | "unreadable";
  /** short owned edits, e.g. ["Mesa main", "XeSS launch helper"] */
  changes: string[];
}
export interface Inventory {
  checked_at: Seconds;
  /** all seven, including optional/uninstalled entries */
  components: Component[];
  shared: FileChange[];
  cached_bytes: number | null;
  game: null | {
    appid: number;
    files: FileChange[];
    options: SteamChange;
    proton: SteamChange;
    remove_blocked: string | null;
  };
}
/** left names preserved items: any entry means partial completion. Not in the design spec: affected names what was
 *  written (the Proton versions for repairProton, the files or folders for a component). */
export type ChangeReply = ReadResult<{ applies: Applies; left: string[]; affected?: string[] }>;
/** installedOverview(null, null, null) works without a game. Read on Installed entry, Refresh and after a change. */
export const installedOverview = callable<
  [appid: number | null, launchOptions: string | null, compatTool: string | null], ReadResult<Inventory>
>("installed_overview");
/** Progress events: op "repair_component". */
export const repairComponent = callable<[id: ComponentId], ChangeReply>("repair_component");
export const removeComponent = callable<[unit: RemovalUnit], ChangeReply>("remove_component");
export const repairProton = callable<
  [appid: number, launchOptions: string, compatTool: string, running: boolean], ChangeReply
>("repair_proton");
