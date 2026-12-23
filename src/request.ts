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
