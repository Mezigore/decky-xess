import { useEffect, useMemo, useState } from "react";

import * as backend from "./backend";
import type { ExeChoice } from "./backend";
import { createOperations } from "./ops";
import { createRequest, sharePending } from "./request";
import * as steam from "./steam";

export const RUNNING = -1;
export const DETAILS = "/decky-xess/details";
export const operations = createOperations();
export const readGlobal = sharePending(backend.globalStatus);

// kept outside the component: Decky mounts the panel again each time the Quick Access menu opens, and a
// dropdown's menu opens outside it
export const remembered = { choice: RUNNING, details: 0, appId: null as number | null, advanced: false };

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

export async function readGame(appId: number, preview?: ExeChoice | { details: true }) {
  const { options: opts, tool } = await steam.readAppDetails(appId);
  const report = await backend.gameReport(appId, opts ?? "", !!steam.runningTitle(appId), tool, preview);
  if (report.appid !== appId) throw new Error(report.error ?? "Steam returned a different game. Refresh and try again.");
  return { report, optionsUnread: opts === null };
}
