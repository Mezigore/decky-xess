import type { LaunchCheck, ReadResult, RunReply } from "./backend";
import { formatTimes } from "./panel";

export function launchNotice(check: LaunchCheck) {
  if (!check.expects || !check.problems.length) return null;
  const reason = check.problems[0];
  return { title: check.refused ? "Game won't start" : "XMX unavailable",
    body: reason.length <= 44 ? reason : "Open the XeSS panel for the reason.", critical: true, duration: 8000 };
}

/** One toast per run, as the backend wrote it from the run's evidence (a matched GPU hang first), times local. */
export function runNotice(r: ReadResult<RunReply>, now = new Date()) {
  if ("error" in r || !r.notice || r.stale) return null;
  const { title, body, critical } = r.notice;
  return { title: formatTimes(title, r, now), body: formatTimes(body, r, now), critical,
    ...(critical ? { duration: 10000 } : {}) };
}
