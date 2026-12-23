export type Source = "global" | "inject" | "overlay" | "package" | "tools" | "fg";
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
}

/** Outlives the Quick Access panel. A second press must not queue a stale switch. */
export function createOperations() {
  let state: Operation = { busy: null, status: null, revision: 0 };
  let selection = 0;
  const listeners = new Set<() => void>();
  function publish(change: Partial<Operation>) {
    state = { ...state, ...change };
    listeners.forEach((notify) => notify());
  }

  const act: Act = async (label, work, source) => {
    if (state.busy) return;
    const start = selection;
    publish({ busy: label, source, status: null });
    let status: string | null;
    try {
      status = await work();
    } catch (error) {
      status = error instanceof Error ? error.message : String(error);
    }
    publish({ busy: null, progress: undefined, source: undefined,
      status: start === selection ? status : null, revision: state.revision + 1 });
  };

  return {
    act,
    progress(event: Progress) {
      const { busy, source } = state;
      const op = source === "global" || source === "package" ? "setup_package"
        : source === "inject" || source === "tools" ? "setup_tools" : source === "fg" ? "set_frame_generation" : null;
      if (busy && event.op === op) publish({ progress: event.stage ? event : undefined });
    },
    snapshot: () => state,
    subscribe(notify: () => void) {
      listeners.add(notify);
      return () => { listeners.delete(notify); };
    },
    clearStatus() {
      ++selection;
      publish({ status: null });
    },
  };
}
