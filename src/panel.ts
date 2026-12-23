import type { GlobalState, Report } from "./backend";

export type Step = { text: string; action?: "pending" | "restart" | "experimental"; state?: NonNullable<Report["summary"]>["state"] };

export function newerXeSS(r: Report): string {
  const check = r.xess_latest;
  if (check?.allowed && check.version && r.xess_target) {
    return `Automatic: XeSS ${check.version} → ${r.xess_target} at launch`;
  }
  return check?.reason ?? "Couldn't identify the game's XeSS version.";
}

export function xmxBlock(r: Report, g = r.global): string | undefined {
  if (g?.config.enabled && g.check?.ok === false) return "XMX could not start. See Advanced → Details.";
  if (g?.restart_needed) return "Restart Game Mode.";
  if (!r.settings?.xmx && !g?.active) return "Switch on XMX for every game.";
  if (r.support?.ok !== true) return "XMX support not verified. See Advanced → Details.";
  if (r.proton_hides_intel) return "Use Proton Experimental.";
  if (!r.proton_files || !r.prefix_files?.ready) return "Start the game once with Proton.";
  if (r.proton_files.igdext !== "shim") return "Proton needs XMX setup again. See Advanced → Details.";
  return undefined;
}

function gameBlock(r: Report) {
  if (r.settings?.fg) return "Set frame generation to No override first.";
  if (r.files?.anticheat.length) return "Game files protected or scan incomplete.";
  if (!r.has_dlss_fsr) return r.has_xess ? "The game has its own XeSS." : "No DLSS or FSR upscaler found.";
  if (!r.injection?.candidates.length) return "Game executable not found.";
  if (!r.injection.selected) return "Choose the game executable in Advanced.";
  if (r.injection.other.length) return "Another tool is in the game folder.";
  if (r.route === "manual" || r.options_problems?.length) return "Check the game's launch options in Details.";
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
  if (readOnly) return { text: "Read-only mode is on in Advanced." };
  if (r?.pending_options) {
    if (r.running) return close(r.name ?? "the game");
    return { text: "Launch options not confirmed.", action: "pending" };
  }
  if (g.config.enabled && g.check?.ok === false) return { state: "blocked", text: "XMX could not start. See Advanced → Details." };
  if (g.restart_needed) return running ? close(running) : { text: "Restart Game Mode to apply XMX changes.", action: "restart" };
  if (!r?.found) return { text: r?.error ?? "Pick a game above or start one." };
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
  if (summary?.state === "failed" || last === "unchanged") return summary ?? { text: "XeSS setup failed at launch. See Details." };
  if (s?.inject && last === "dlss_hidden" && !s.spoof) return { text: "DLSS missing? Try GPU spoofing in Advanced." };
  if (r.xess_needs_dx12 && !s?.inject && !s?.fg) return { text: "XeSS greyed out? Choose DirectX 12 in the game's settings." };
  if (last === "not_used" && s?.inject) return { text: "XeSS was not used. Choose DLSS or FSR in the game's menu." };
  const menu = (text: string): Step => summary?.state === "ready" ? { state: "ready", text: `Ready. ${text}` } : { text };
  if (s?.inject) return menu("Choose DLSS or FSR in the game's menu.");
  if (s?.fsr_xess) return menu("Choose FSR and frame generation in the game's menu.");
  if (s?.fg) return menu("Turn on XeSS frame generation in the game's menu.");
  if (r.running || last === "no_canary" || last === "not_used") return { text: "XMX not verified yet. Choose XeSS in the game's menu." };
  return summary ?? { text: "Not verified yet: start the game once." };
}

/** Operation failures can include driver diagnostics. Keep the full reply on the Details page. */
export function playerResult(text: string) {
  const technical = /DP4a|XMX check|shim|wrapper|dxgi|canary|\broute\b/i;
  if (text.length <= 180 && !technical.test(text)) return text;
  const [first] = text.split("\n");
  const summary = first.length <= 100 && !technical.test(first) ? first : "Could not finish setup.";
  return `${summary} See Advanced → Details.`;
}
