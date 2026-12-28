import { useEffect, useMemo, useState } from "react";

import * as backend from "./backend";
import type { ExeChoice } from "./backend";
import { operations } from "./ops";
import { createRequest, sharePending } from "./request";
import * as steam from "./steam";

export { operations } from "./ops";
export { chooseGame, currentGame, currentSubject, followRunning, useSubject } from "./subject";

export const DETAILS = "/decky-xess/details";
export const readGlobal = sharePending(backend.globalStatus);

// The route and panel mount separately. Keep uncommitted choices for the same
// game only, so choosing an executable still works before enabling replacement.
export type Draft = { id: number | null; exe?: ExeChoice; patcher?: boolean; spoof?: boolean };
export const remembered = { draft: { id: null } as Draft };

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

/** reply: the wire's GameReply (checklist, Tile); optionsUnread: Steam didn't return the launch options. */
export async function readGame(appId: number, preview?: ExeChoice | { details: true }) {
  const { options: opts, tool } = await steam.readAppDetails(appId);
  const reply = await backend.gameReport(appId, opts, !!steam.runningTitle(appId), tool, preview);
  if (reply.appid !== appId) {
    throw new Error(("error" in reply && reply.error) || "Steam returned a different game. Refresh and try again.");
  }
  return { reply, optionsUnread: opts === null };
}
