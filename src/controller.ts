import { useEffect, useMemo, useState } from "react";

import * as backend from "./backend";
import type { DriverChoice, ExeChoice } from "./backend";
import { operations } from "./ops";
import { legacyReport } from "./panel";
import { createRequest, sharePending } from "./request";
import * as steam from "./steam";

export { operations } from "./ops";
export { chooseGame, currentGame, currentSubject, followRunning, useSubject } from "./subject";

/** The old panel's "Current game" choice: the views that still use a dropdown follow Steam with it. */
export const RUNNING = -1;
export const DETAILS = "/decky-xess/details";
export const readGlobal = sharePending(backend.globalStatus);

// The route and panel mount separately. Keep uncommitted choices for the same
// game only, so choosing an executable still works before enabling replacement.
export type Draft = { id: number | null; exe?: ExeChoice; patcher?: boolean; spoof?: boolean };
// choice, details, appId and advanced: the panel before the redesign (dropdown and Advanced section).
export const remembered = {
  draft: { id: null } as Draft, driver: undefined as DriverChoice | undefined,
  choice: RUNNING, details: 0, appId: null as number | null, advanced: false,
};

export function useOperations() {
  const [state, setState] = useState(operations.snapshot);
  useEffect(() => {
    const update = () => setState(operations.snapshot());
    const unsubscribe = operations.subscribe(update);
    update();
    return unsubscribe;
  }, []);
  return state;
}

/** A new key hides the old answer immediately, before React runs the next effect. */
export function useRefresh<T>(key: string, read: () => Promise<T>) {
  const [request] = useState(createRequest);
  const task = useMemo(() => ({ read }), [key]);
  const [result, setResult] = useState<{ task: typeof task; value?: T; error?: string }>();
  useEffect(() => {
    request.run(task.read, (value) => setResult({ task, value }), (error) => setResult({ task, error }));
    return request.cancel;
  }, [task, request]);
  return result?.task === task ? result : null;
}

/** reply: the wire's GameReply (checklist, Tile); report: the same for the current views (panel.legacyReport). */
export async function readGame(appId: number, preview?: ExeChoice | { details: true }) {
  const { options: opts, tool } = await steam.readAppDetails(appId);
  const reply = await backend.gameReport(appId, opts, !!steam.runningTitle(appId), tool, preview);
  if (reply.appid !== appId) {
    throw new Error(("error" in reply && reply.error) || "Steam returned a different game. Refresh and try again.");
  }
  return { report: legacyReport(reply), reply, optionsUnread: opts === null };
}
