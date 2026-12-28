export type Source = "global" | "inject" | "overlay" | "package" | "tools" | "fg" | "game" | "cleanup" | "plugin";
export type Act = (label: string, work: () => Promise<string | null>, source?: Source) => Promise<void>;

export interface Progress {
  op: "setup_package" | "setup_tools" | "set_frame_generation";
  stage: string;
  done: number;
  total: number;
}

export interface Operation {
  busy: string | null;
  source?: Source;
  progress?: Progress;
  status: string | null;
  revision: number;
  /** games whose exit result is still being collected (the run check shows "Checking the run…") */
  checking?: number[];
}

/** Outlives the Quick Access panel. A second press must not queue a stale switch. */
export function createOperations() {
  let state: Operation = { busy: null, status: null, revision: 0 };
  let selection = 0;
  let expiry: ReturnType<typeof setTimeout> | undefined;
  const listeners = new Set<() => void>();
  function publish(change: Partial<Operation>) {
    state = { ...state, ...change };
    listeners.forEach((notify) => notify());
  }

  function clearStatus() {
    ++selection; // A game can also start or exit while the operation is in flight.
    clearTimeout(expiry);
    if (state.status) publish({ status: null, source: undefined });
  }

  const act: Act = async (label, work, source) => {
    if (state.busy) return;
    const start = selection;
    clearTimeout(expiry);
    publish({ busy: label, source, status: null });
    let status: string | null;
    try {
      status = await work();
    } catch (error) {
      status = error instanceof Error ? error.message : String(error);
    }
    if (start !== selection) status = null;
    if (status) expiry = setTimeout(clearStatus, 60_000);
    publish({ busy: null, progress: undefined, source: status ? source : undefined,
      status, revision: state.revision + 1 });
  };

  return {
    act,
    progress(event: Progress) {
      const { busy, source } = state;
      const op = source === "global" || source === "package" ? "setup_package"
        : source === "inject" || source === "tools" ? "setup_tools" : source === "fg" ? "set_frame_generation" : null;
      if (busy && event.op === op) publish({ progress: event.stage ? event : undefined });
    },
    /** A run's exit was seen (on) or its result arrived (off): views re-read once it has. */
    checking(appid: number, on: boolean) {
      const others = (state.checking ?? []).filter((id) => id !== appid);
      publish(on ? { checking: [...others, appid] } : { checking: others, revision: state.revision + 1 });
    },
    snapshot: () => state,
    subscribe(notify: () => void) {
      listeners.add(notify);
      return () => { listeners.delete(notify); };
    },
    clearStatus,
  };
}

/** The plugin's one queue, shared by the panel, the page and the running-game subject. */
export const operations = createOperations();
