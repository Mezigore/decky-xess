/** Quick Access can remount while a read is in flight. Never share across an operation or keep a settled result. */
export function sharePending<T>(read: () => Promise<T>) {
  let pending: { revision: number; value: Promise<T> } | undefined;
  return (revision: number) => {
    if (pending?.revision === revision) return pending.value;
    const value = read().finally(() => {
      if (pending?.value === value) pending = undefined;
    });
    pending = { revision, value };
    return value;
  };
}

/** Only the latest refresh owns the view, including its error and loading state. */
export function createRequest() {
  let generation = 0;
  return {
    cancel() {
      ++generation;
    },
    async run<T>(read: () => Promise<T>, apply: (value: T) => void, fail: (error: string) => void, done?: () => void) {
      const mine = ++generation;
      try {
        const value = await read();
        if (mine === generation) apply(value);
      } catch (error) {
        if (mine === generation) fail(String(error));
      } finally {
        if (mine === generation) done?.();
      }
    },
  };
}
