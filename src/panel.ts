import type { DriverPicker, FoundReport, Seconds, TokenTimes } from "./backend";

// Additional evidence supplied by game_report alongside the five checks.
export type Game = FoundReport & {
  driver_state?: Omit<NonNullable<DriverPicker["game"]>, "appid">;
  proton_name?: string | null;
  compat_tool?: string | null;
  last_run: { optiscaler?: { lines: string[] } | null };
};

export function newerXeSS(r: Pick<Game, "xess_latest" | "xess_target">): string {
  const check = r.xess_latest;
  if (check?.allowed && check.version && r.xess_target) {
    return `Automatic: XeSS ${check.version} → ${r.xess_target} at launch`;
  }
  return check?.reason ?? "Couldn't identify the game's XeSS version.";
}

export function xmxBlock(r: Game, g = r.global): string | undefined {
  if (g?.config.enabled && g.check?.ok === false) return "XMX could not start. See Diagnostics.";
  if (g?.restart_needed) return "Restart Game Mode.";
  if (!r.settings?.xmx && !g?.active) return "Switch on XMX for every game.";
  if (r.support?.ok !== true) return "Check driver support first.";
  if (r.proton_hides_intel) return "Use Proton Experimental.";
  if (!r.proton_files || !r.prefix_files?.ready) return "Start the game once with Proton.";
  if (r.proton_files.igdext !== "shim") return "Repair Proton setup first.";
  return undefined;
}

function gameBlock(r: Game) {
  if (r.settings?.fg) return "Turn off frame generation first.";
  if (r.files?.anticheat.length) return "Game files protected or scan incomplete.";
  if (!r.has_dlss_fsr) return r.has_xess ? "The game has its own XeSS." : "No DLSS or FSR upscaler found.";
  if (!r.injection?.candidates.length) return "Game executable not found.";
  if (!r.injection.selected) return "Choose the executable in Game settings.";
  if (r.injection.other.some((n) => n.toLowerCase() === "libxess_dx11.dll")) return "The game has its own libxess_dx11.dll.";
  if (r.injection.other.length) return "Another tool is in the game folder.";
  if (r.route === "manual" || r.options_problems?.length) return "Check launch options in Diagnostics.";
  return undefined;
}

export function injectionBlock(r: Game, g = r.global) {
  return gameBlock(r) ?? xmxBlock(r, g);
}

// --- times: "{hangTime}" and "{endTime}" in the backend's copy ------------------------------------------------------

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** Local 24-hour time: "17:22" today, "27 Dec 17:22" earlier this year, "27 Dec 2025 17:22" before. */
export function clock(t: Seconds, now = new Date(), dateRequired = false): string {
  const d = new Date(t * 1000);
  const hm = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  if (!dateRequired && d.toDateString() === now.toDateString()) return hm;
  const day = `${d.getDate()} ${MONTHS[d.getMonth()]}`;
  return d.getFullYear() === now.getFullYear() ? `${day} ${hm}` : `${day} ${d.getFullYear()} ${hm}`;
}

export function runInterval({ start, end }: Game["last_run"]) {
  if (!start || !end) return start ? clock(start) : end ? clock(end) : "";
  const crossed = new Date(start * 1000).toDateString() !== new Date(end * 1000).toDateString();
  const now = new Date();
  return `${clock(start, now, crossed)}–${clock(end, now, crossed)}`;
}

export function checkedTime(t: Seconds) {
  return `${clock(t)}:${String(new Date(t * 1000).getSeconds()).padStart(2, "0")}`;
}

type RunTimes = { gpu_hang?: { time: Seconds } | null; end?: Seconds | null };

/** The times of the reserved tokens: a run's (GPU hang, exit), or a Tile's own. */
export function tokenTimes(src?: RunTimes | TokenTimes | null): TokenTimes {
  if (!src) return {};
  if ("hangTime" in src || "endTime" in src) return src as TokenTimes;
  const run = src as RunTimes;
  return { hangTime: run.gpu_hang?.time, endTime: run.end };
}

/** Fills "{hangTime}" (the GPU hang) and "{endTime}" (the exit); an unknown time goes with its " · " or " at ". */
export function formatTimes(text: string, src?: RunTimes | TokenTimes | null, now = new Date()): string {
  const times = tokenTimes(src);
  for (const key of ["hangTime", "endTime"] as const) {
    const token = `{${key}}`;
    const t = times[key];
    text = t ? text.split(token).join(clock(t, now))
      : text.split(` · ${token}`).join("").split(` at ${token}`).join("").split(token).join("");
  }
  return text;
}

// Remove these names with the remaining imports in backend.ts and controller.ts. All consumers now use wire data.
function unchanged<T>(value: T) { return value; }
export { unchanged as legacyCard, unchanged as legacyOverview, unchanged as legacyReport };

/** Operation failures can include driver diagnostics. Keep the full reply in Diagnostics. */
export function playerResult(text: string) {
  text = text.replace(/Advanced → Details/g, "Game settings").replace(/\bAdvanced\b/g, "Game settings");
  const technical = /DP4a|XMX check|shim|wrapper|dxgi|canary|\bICD\b|fakenvapi|\broute\b|%command%|(?:^|\s)\/?~?\/\w/i;
  if (text.length <= 180 && !technical.test(text)) return text;
  const [first] = text.split("\n");
  const summary = first.length <= 100 && !technical.test(first) ? first : "Could not finish setup.";
  return `${summary} See Diagnostics.`;
}
