import { staticClasses } from "@decky/ui";
import { addEventListener, definePlugin, removeEventListener, routerHook, toaster } from "@decky/api";
import { FaMicrochip } from "react-icons/fa";

import * as backend from "./backend";
import { DETAILS, operations } from "./controller";
import { launchNotice, runNotice } from "./notices";
import * as steam from "./steam";
import { Content } from "./views/content";
import { Details } from "./views/details";

/** Show every failure, but only the first success after a change. */
function watchRuns() {
  const starts = new Map<number, number>();
  return steam.onAppLifetime(async (appId, isRunning) => {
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
}

export default definePlugin(() => {
  const runs = watchRuns();
  const progress = addEventListener("progress", operations.progress);
  routerHook.addRoute(DETAILS, Details, { exact: true });
  return {
    name: "XeSS (XMX)",
    titleView: <div className={staticClasses.Title}>XeSS (XMX)</div>,
    content: <Content />,
    icon: <FaMicrochip />,
    onDismount() {
      operations.clearStatus();
      routerHook.removeRoute(DETAILS);
      removeEventListener("progress", progress);
      runs.unregister();
    },
  };
});
