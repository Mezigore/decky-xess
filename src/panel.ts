import type { GlobalState, Report } from "./backend";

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
  if (r.injection.other.length) return "Another tool is in the game folder.";
  if (r.route === "manual" || r.options_problems?.length) return "Check launch options in Diagnostics.";
  return undefined;
}

export function injectionBlock(r: Report, g = r.global) {
  return gameBlock(r) ?? xmxBlock(r, g);
}

/** One instruction and at most one recovery row. Never surface raw driver or launch errors here. */
export function nextStep(r: Report | null, g: GlobalState, running: string | null, readOnly: boolean): Step {
  const close = (name: string) => ({ text: `Close ${name} first.` });
  const summary = r?.summary;
  const last = r?.last_run?.status;
  if (r?.launch_block && summary) {
    const action = readOnly ? undefined : r.pending_options ? "pending" : r.launch_block.action;
    return { ...summary, action: (action === "restart" ? running : r.running) ? undefined : action };
  }
  if (summary?.state === "active" && last !== "not_used" && last !== "dlss_hidden" && !r?.pending_options && !g.restart_needed) return summary;
  if (readOnly) return { text: "Read-only mode is on in Diagnostics." };
  if (r?.pending_options) {
    if (r.running) return close(r.name ?? "the game");
    return { text: "Launch options not confirmed.", action: "pending" };
  }
  if (g.config.enabled && g.check?.ok === false) return { state: "blocked", text: "XMX could not start. See Diagnostics." };
  if (g.restart_needed) return running ? close(running) : { text: "Restart Game Mode to apply XMX changes.", action: "restart" };
  if (!r?.found) return { text: r?.error ?? "Start a game or choose one below." };
  const s = r.settings;
  if (!s?.inject && !s?.fg && !r.has_xess) {
    const reason = gameBlock(r);
    if (reason) return { text: reason };
  }
  if (!s?.xmx && !g.active && running) return close(running);
  const blocked = xmxBlock(r, g);
  if (blocked) {
    if (r.running) return close(r.name ?? "the game");
    if (r.proton_hides_intel && (s?.xmx || g.active) && r.support?.ok === true) {
      return { state: "blocked", text: "This Proton hides your Intel GPU from XeSS.", action: "experimental" };
    }
    return summary && (summary.state === "unverified" || summary.state === "blocked") ? summary : { text: blocked };
  }
  if ((s?.inject || s?.fsr_xess) && r.files?.anticheat.length) return { text: "Game files protected. Switch off the replacement." };
  if ((s?.xmx || s?.inject || s?.fg || s?.overlay) && r.route !== "plugin") {
    return { text: "Plugin files missing from this game's launch options." };
  }
  if (!r.has_xess && !s?.inject && !s?.fg) {
    return r.running ? close(r.name ?? "the game") : { text: "Switch on XeSS in place of DLSS/FSR." };
  }
  if (summary?.state === "failed" || last === "unchanged") return summary ?? { text: "XeSS setup failed at launch. See Diagnostics." };
  if (s?.inject && last === "dlss_hidden" && !s.spoof) return { text: "DLSS missing? Try GPU spoofing in Game settings." };
  if (r.xess_needs_dx12 && !s?.inject && !s?.fg) return { text: "XeSS greyed out? Choose DirectX 12 in the game's settings." };
  if (last === "not_used" && s?.inject) return { text: "XeSS was not used. Choose DLSS or FSR in the game's menu." };
  const menu = (text: string): Step => summary?.state === "ready" ? { state: "ready", text: `Ready. ${text}` } : { text };
  if (s?.inject) return menu("Choose DLSS or FSR in the game's menu.");
  if (s?.fsr_xess) return menu("Choose FSR and frame generation in the game's menu.");
  if (s?.fg) return menu("Turn on XeSS frame generation in the game's menu.");
  if (r.running || last === "no_canary" || last === "not_used") return { text: "XMX not verified yet. Choose XeSS in the game's menu." };
  return summary ?? { text: "Not verified yet: start the game once." };
}

/** Operation failures can include driver diagnostics. Keep the full reply in Diagnostics. */
export function playerResult(text: string) {
  const technical = /DP4a|XMX check|shim|wrapper|dxgi|canary|\broute\b|%command%|(?:^|\s)\/?~?\/\w/i;
  if (text.length <= 180 && !technical.test(text)) return text;
  const [first] = text.split("\n");
  const summary = first.length <= 100 && !technical.test(first) ? first : "Could not finish setup.";
  return `${summary} See Diagnostics.`;
}

export type ChipText = "Verified" | "Ready" | "Not verified" | "Won't start" | "Off" | "No XeSS path";
type Headline = { title: string; chip: ChipText; hint?: string };

/** Verified means the XMX self-test passed. Only claim actual use with a matching upscaler log. */
export function headline(r: Report | null, g: GlobalState | null, step: Step): Headline {
  const s = r?.settings;
  if (r?.launch_block) {
    const { reason, tip } = r.launch_block;
    return { title: reason.replace(/\.$/, ""), chip: "Won't start", hint: step.action ? undefined : tip };
  }
  if (!g || (!r && (step.state === "failed" || step.reading))) {
    return { title: "XeSS status", chip: "Not verified", hint: step.text };
  }
  if (g.config.enabled && g.check?.ok === false) return { title: "XMX failed", chip: "Not verified", hint: "See Diagnostics." };
  if (r?.pending_options) return { title: "Setup pending", chip: "Not verified", hint: "Check launch options in Game settings." };
  if (g.restart_needed) return { title: "Restart needed", chip: "Not verified", hint: step.action ? undefined : step.text };
  if (!r?.found) return r ? { title: "Game unavailable", chip: "Not verified", hint: r.error }
    : { title: "XeSS on XMX", chip: g.active ? "Ready" : "Off", hint: step.text };
  if (!r.has_xess && !s?.inject && !s?.fg && !s?.fsr_xess && (!r.has_dlss_fsr || r.files?.anticheat.length)) {
    return { title: r.files?.anticheat.length ? "Protected files" : "Game defaults", chip: "No XeSS path" };
  }
  if (!g.active && !s?.xmx) return { title: "XMX is off", chip: "Off" };
  if (step.state === "active") return { title: r.last_run?.used ? "XeSS on XMX" : "XMX available", chip: "Verified" };
  if (step.action === "experimental") return { title: "Change Proton", chip: "Not verified", hint: "Proton hides the Intel GPU." };
  if (step.state === "ready") return { title: "XeSS on XMX", chip: "Ready", hint: step.text.replace(/^Ready\. /, "") };
  if (!r.has_xess && !s?.inject && !s?.fg && !s?.fsr_xess) return { title: "XeSS replacement", chip: "Off" };
  return { title: "XeSS on XMX", chip: "Not verified", hint: step.text };
}

const version = (v?: string | null) => v ? ` ${v.split(".").slice(0, 3).join(".")}` : "";

export function pathText(r: Report, g: GlobalState | null) {
  const s = r.settings;
  const dlss = r.files?.dlls.some((d) => d.name.toLowerCase() === "nvngx_dlss.dll");
  const input = dlss && !r.has_fsr ? "DLSS" : !dlss && r.has_fsr ? "FSR" : "DLSS/FSR";
  const xmx = r.summary?.state === "active" && !g?.restart_needed ? " · XMX" : "";
  if (s?.fsr_xess) return `FSR → XeSS${version(r.xess_target)}${xmx}`;
  if (s?.inject) return `${r.has_dlss_fsr ? input : "DLSS/FSR"} → XeSS${version(r.injection?.tools.libxess)}${xmx}`;
  if (r.has_xess) {
    const auto = r.xess_latest?.allowed && ((g?.active && g.config.xess_latest !== false) || (s?.xmx && s.xess_latest));
    const own = `Own XeSS${version(r.xess_latest?.version)}`;
    return auto ? `${own} →${version(r.xess_target)} · Automatic` : own + xmx;
  }
  if (r.files?.anticheat.length) return r.files.anticheat.some((a) => a.name === "scan incomplete")
    ? "Game scan incomplete" : "Anti-cheat detected";
  return r.has_dlss_fsr ? `${input} available` : "No XeSS, DLSS or FSR found";
}
