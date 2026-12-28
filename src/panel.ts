import type {
  CardResult, CardState, ChecklistRow, GameCard, GameReply, GlobalState, Mark, OverviewEntry, Report, Seconds, Tile,
  TileCard, TileResult, TokenTimes,
} from "./backend";

export type Step = { text: string; reading?: boolean; action?: "pending" | "restart" | "experimental"; state?: NonNullable<Report["summary"]>["state"] };

export function newerXeSS(r: Report): string {
  const check = r.xess_latest;
  if (check?.allowed && check.version && r.xess_target) {
    return `Automatic: XeSS ${check.version} → ${r.xess_target} at launch`;
  }
  return check?.reason ?? "Couldn't identify the game's XeSS version.";
}

export function xmxBlock(r: Report, g = r.global): string | undefined {
  if (g?.config.enabled && g.check?.ok === false) return "XMX could not start. See Diagnostics.";
  if (g?.restart_needed) return "Restart Game Mode.";
  if (!r.settings?.xmx && !g?.active) return "Switch on XMX for every game.";
  if (r.support?.ok !== true) return "XMX support not verified. See Diagnostics.";
  if (r.proton_hides_intel) return "Use Proton Experimental.";
  if (!r.proton_files || !r.prefix_files?.ready) return "Start the game once with Proton.";
  if (r.proton_files.igdext !== "shim") return "Proton needs XMX setup again. See Diagnostics.";
  return undefined;
}

function gameBlock(r: Report) {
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

export function injectionBlock(r: Report, g = r.global) {
  return gameBlock(r) ?? xmxBlock(r, g);
}

// --- times: "{hangTime}" and "{endTime}" in the backend's copy ------------------------------------------------------

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** Local 24-hour time: "17:22" today, "27 Dec 17:22" earlier this year, "27 Dec 2025 17:22" before. */
export function clock(t: Seconds, now = new Date()): string {
  const d = new Date(t * 1000);
  const hm = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  if (d.toDateString() === now.toDateString()) return hm;
  const day = `${d.getDate()} ${MONTHS[d.getMonth()]}`;
  return d.getFullYear() === now.getFullYear() ? `${day} ${hm}` : `${day} ${d.getFullYear()} ${hm}`;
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

// --- compatibility for the current views until they read GameReply and Tiles ----------------------------------------

const CHIPS: Record<CardState, string> = {
  verified: "VERIFIED", ready: "READY", unverified: "NOT VERIFIED", failed: "FAILED", wont_start: "WON'T START", off: "OFF",
  none: "NO XESS PATH",
};

function cardState(tile: Tile): CardState {
  const marks: Record<Mark, CardState> = { pass: tile.primary === "run" ? "verified" : "ready", fail: "failed",
    pending: "unverified", neutral: "unverified" };
  if (tile.state === "neutral" && tile.primary === "upscaler" && tile.compact.startsWith("No XeSS")) return "none";
  if (tile.state === "neutral" && (tile.primary === "xmx" || tile.primary === "upscaler")) return "off";
  return marks[tile.state];
}

/** The old GameCard from a Tile: its compact line as the path, its mark as the chip. */
export function legacyCard(t: TileCard, run?: RunTimes | TokenTimes | null): GameCard;
export function legacyCard(t: TileResult, run?: RunTimes | TokenTimes | null): CardResult;
export function legacyCard(t: TileResult, run?: RunTimes | TokenTimes | null): CardResult {
  if (!t || "error" in t) return t;
  const state = cardState(t);
  return { appid: t.appid, state, chip: CHIPS[state], path: formatTimes(t.compact, t.times ?? run), facts: [],
    inputs: t.inputs };
}

export function legacyOverview(list: OverviewEntry<TileCard>[] | { error: string }) {
  if (!Array.isArray(list)) return list;
  return list.map((e) => ({ ...e, card: e.card ? legacyCard(e.card) : null }));
}

const SUMMARY: Record<Mark, NonNullable<Report["summary"]>["state"]> = {
  pass: "ready", fail: "failed", neutral: "unverified", pending: "unverified",
};

export function primaryRow(r: Pick<Report, "checklist" | "tile"> | null | undefined): ChecklistRow | undefined {
  return r?.checklist?.find((row) => row.id === r.tile?.primary);
}

/** The views' Report from the wire's GameReply: launch options "" for unread, the Tile as the old card, the leading
 *  check as the old summary. */
export function legacyReport(reply: GameReply): Report {
  if (!reply.found) return { appid: reply.appid, found: false, error: reply.error, launch_options: "" };
  const { card, last_run, launch_options, ...rest } = reply;
  const run = { ...last_run, used: last_run.used ?? undefined, fallback: last_run.fallback };
  const r: Report = { ...rest, launch_options: launch_options ?? "", last_run: run, tile: card,
    card: legacyCard(card, last_run) };
  const lead = primaryRow(r);
  if (lead) {
    const state = lead.id === "run" && lead.state === "pass" ? "active" : SUMMARY[lead.state];
    r.summary = { state, text: formatTimes(lead.text, last_run) };
  }
  return r;
}

const ACTIONS: Partial<Record<NonNullable<ChecklistRow["action"]>, Step["action"]>> = {
  retry_options: "pending", restart: "restart", experimental: "experimental",
};

/** The Quick Access step: the leading check's sentence and, for the three fixes the panel has buttons for, its action. */
export function nextStep(r: Report | null, g: GlobalState, running: string | null, readOnly: boolean): Step {
  const lead = primaryRow(r);
  if (!r?.found || !lead) {
    if (g.config.enabled && g.check?.ok === false) return { state: "blocked", text: "XMX could not start. See Diagnostics." };
    if (g.restart_needed) {
      return running || readOnly ? { text: "Restart Game Mode to apply XMX changes." }
        : { text: "Restart Game Mode to apply XMX changes.", action: "restart" };
    }
    return { text: r?.error ?? "Start a game or choose one below." };
  }
  const action = ACTIONS[lead.action ?? "refresh"];
  const locked = readOnly || (action === "restart" ? !!running : !!r.running);
  const state = lead.id === "run" && lead.state === "pass" ? "active" : SUMMARY[lead.state];
  return { text: formatTimes(lead.text, r.last_run as RunTimes | TokenTimes | null), state,
    ...(action && !locked ? { action } : {}) };
}

/** Operation failures can include driver diagnostics. Keep the full reply in Diagnostics. */
export function playerResult(text: string) {
  const technical = /DP4a|XMX check|shim|wrapper|dxgi|canary|\broute\b|%command%|(?:^|\s)\/?~?\/\w/i;
  if (text.length <= 180 && !technical.test(text)) return text;
  const [first] = text.split("\n");
  const summary = first.length <= 100 && !technical.test(first) ? first : "Could not finish setup.";
  return `${summary} See Diagnostics.`;
}

type Headline = Pick<GameCard, "state" | "chip"> & { title: string; hint?: string };

/** The Quick Access header: the leading check's sentence and the Tile's chip (its compact line is the card's path). */
export function headline(r: Report | null, g: GlobalState | null, step: Step): Headline {
  const lead = primaryRow(r);
  if (r?.card && lead) {
    const { state, chip } = r.card;
    const title = formatTimes(lead.text, r.last_run as RunTimes | TokenTimes | null);
    return { title, state, chip, hint: step.text && step.text !== title ? step.text : undefined };
  }
  const state: CardState = !g || step.reading || step.state === "failed" || r || g.check?.ok === false ? "unverified"
    : g.active ? "ready" : "off";
  const title = r && !r.found ? "Game unavailable" : !g ? "Checking…" : g.active ? "XMX active" : "XMX is off";
  return { title, state, chip: CHIPS[state], hint: r?.error ?? step.text };
}
