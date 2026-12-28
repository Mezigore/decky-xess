import type { LaunchCheck, RunResult } from "./backend";

export function launchNotice(check: LaunchCheck) {
  if (!check.expects || !check.problems.length) return null;
  const reason = check.problems[0];
  return { title: check.refused ? "Game won't start" : "XMX unavailable",
    body: reason.length <= 44 ? reason : "Open the XeSS panel for the reason.", critical: true, duration: 8000 };
}

export function runNotice(r: RunResult) {
  if (!r.expects || r.error) return null;
  if (r.status === "xmx") {
    if (!r.first_after_change) return null;
    const result = r.used ? "verified" : "XMX available";
    const named = `${r.name}: ${result}`;
    return { title: r.used ? "XeSS on XMX ✓" : "XeSS (XMX)",
      body: r.name && named.length <= 44 ? named : r.used ? "XeSS ran on XMX." : "XMX was available to XeSS." };
  }
  if (r.status === "fallback") {
    const f = r.fallback;
    return { title: f ? `${f.label} ran, not XeSS` : "XeSS not used", critical: true, duration: 10000,
      body: f?.reason === "bridge" ? "Switch XeSS in place of DLSS/FSR off and on." : "XeSS didn't start. See the XeSS panel." };
  }
  if (r.status === "not_used") return { title: "XeSS not used", body: "Pick DLSS or FSR in the game's menu." };
  if (r.status === "dlss_hidden") return { title: "DLSS may be hidden", body: "Try GPU spoofing in Advanced." };
  const [title, body] = r.status === "compile_failed" ? ["XeSS without XMX", "XeSS used the slower fallback."]
    : r.status === "refused" ? ["Game didn't start", "Open the XeSS panel for the reason."]
    : r.status === "unchanged" ? ["XeSS setup skipped", "Game started without the plugin."]
    : ["XMX not verified", "See Advanced → Details for this run."];
  return { title, body, critical: true, duration: 10000 };
}
