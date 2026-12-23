export type Act = (label: string, work: () => Promise<string | null>) => Promise<void>;

interface State {
  busy: string | null;
  status: string | null;
  revision: number;
}

/** Outlives the Quick Access panel. A second press must not queue a stale switch. */
export function createOperations() {
  let state: State = { busy: null, status: null, revision: 0 };
  let selection = 0;
  const listeners = new Set<() => void>();
  function publish(change: Partial<State>) {
    state = { ...state, ...change };
    listeners.forEach((notify) => notify());
  }

  const act: Act = async (label, work) => {
    if (state.busy) return;
    const start = selection;
    publish({ busy: label, status: null });
    let status: string | null;
    try {
      status = await work();
    } catch (error) {
      status = error instanceof Error ? error.message : String(error);
    }
    publish({ busy: null, status: start === selection ? status : null, revision: state.revision + 1 });
  };

  return {
    act,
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
