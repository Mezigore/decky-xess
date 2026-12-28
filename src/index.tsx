import { staticClasses } from "@decky/ui";
import { addEventListener, definePlugin, removeEventListener, routerHook, toaster, useQuickAccessVisible } from "@decky/api";
import { Component, ReactNode } from "react";
import { FaMicrochip } from "react-icons/fa";

import * as backend from "./backend";
import { DETAILS, operations } from "./controller";
import type { Progress } from "./ops";
import { followRunning } from "./subject";
import { launchNotice, runNotice } from "./notices";
import * as steam from "./steam";
import { Content } from "./views/content";

/** One notice per run: every failure, but only the first success after a change. The start and the exit share
 *  Steam's start time (since); the exit's time is taken before anything waits. */
function watchRuns() {
  const starts = new Map<number, { since: number; check: Promise<void> }>();
  let timer: ReturnType<typeof setTimeout>;
  followRunning();
  const reg = steam.onAppLifetime(async (appId, isRunning) => {
    const now = Date.now() / 1000;
    followRunning(isRunning);
    clearTimeout(timer);
    timer = setTimeout(followRunning, 500); // The router can lag behind the event.
    operations.clearStatus();
    try {
      if (isRunning) {
        const check = (async () => {
          const opts = await steam.readLaunchOptions(appId);
          const notice = launchNotice(await backend.launchCheck(appId, opts, now));
          if (notice) toaster.toast(notice);
        })();
        starts.set(appId, { since: now, check });
        await check;
        return;
      }
      const start = starts.get(appId);
      starts.delete(appId);
      if (!start) return;
      operations.checking(appId, true);
      let r: Awaited<ReturnType<typeof backend.runResult>> | undefined;
      try {
        // the start record first, even when its call finishes after the exit
        await start.check.catch(() => undefined);
        r = await backend.runResult(appId, start.since, now);
      } finally {
        operations.checking(appId, false); // views re-read the game before the notice shows
      }
      const notice = r && runNotice(r);
      if (notice) toaster.toast(notice);
    } catch (e) {
      console.error("decky-xess", e);
    }
  });
  return { unregister() { clearTimeout(timer); reg.unregister(); } };
}

class PanelBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  componentDidCatch(error: Error) { console.error("decky-xess: panel", error); }
  render() {
    return this.state.failed ? <div role="alert" style={{ padding: "52px 16px" }}>XeSS unavailable. Press B to go back.</div>
      : this.props.children;
  }
}

function Panel() {
  // Re-read Steam and the report on every open, even if Decky kept the panel mounted.
  return useQuickAccessVisible() ? <Content /> : null;
}

export default definePlugin(() => {
  const runs = watchRuns();
  // Component repairs share the package strip, including when the panel remounts mid-download.
  const progress = addEventListener("progress", (event: Omit<Progress, "op"> & { op: Progress["op"] | "repair_component" }) => {
    if (event.op === "repair_component" && operations.snapshot().source !== "package") return;
    operations.progress({ ...event, op: event.op === "repair_component" ? "setup_package" : event.op });
  });
  routerHook.addRoute(DETAILS, () => <PanelBoundary><Content page /></PanelBoundary>, { exact: true });
  return {
    name: "XeSS (XMX)",
    titleView: <div className={staticClasses.Title}>XeSS (XMX)</div>,
    content: <PanelBoundary><Panel /></PanelBoundary>,
    icon: <FaMicrochip />,
    onDismount() {
      operations.clearStatus();
      routerHook.removeRoute(DETAILS);
      removeEventListener("progress", progress);
      runs.unregister();
    },
  };
});
