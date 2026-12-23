import { staticClasses } from "@decky/ui";
import { addEventListener, definePlugin, removeEventListener, routerHook, toaster, useQuickAccessVisible } from "@decky/api";
import { Component, ReactNode } from "react";
import { FaMicrochip } from "react-icons/fa";

import * as backend from "./backend";
import { DETAILS, operations } from "./controller";
import { followRunning } from "./subject";
import { launchNotice, runNotice } from "./notices";
import * as steam from "./steam";
import { Content } from "./views/content";

/** Show every failure, but only the first success after a change. */
function watchRuns() {
  const starts = new Map<number, number>();
  let timer: ReturnType<typeof setTimeout>;
  followRunning();
  const reg = steam.onAppLifetime(async (appId, isRunning) => {
    followRunning(isRunning);
    clearTimeout(timer);
    timer = setTimeout(followRunning, 500); // The router can lag behind the event.
    operations.clearStatus();
    try {
      if (isRunning) {
        starts.set(appId, Date.now() / 1000);
        const opts = await steam.readLaunchOptions(appId);
        const c = await backend.launchCheck(appId, opts ?? "");
        const notice = launchNotice(c);
        if (notice) toaster.toast(notice);
        return;
      }
      const since = starts.get(appId);
      starts.delete(appId);
      if (!since) return;
      const r = await backend.runResult(appId, since);
      const notice = runNotice(r);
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
  const progress = addEventListener("progress", operations.progress);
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
