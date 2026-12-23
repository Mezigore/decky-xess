type Details = { strLaunchOptions?: string; strCompatToolName?: string };
type Register = (receive: (details?: Details | null) => void) => { unregister(): void };
type Fields = { options: string | null; tool: string | null };

/** Steam can send partial updates or answer synchronously, before we have the registration. */
export function readFields(register: Register, timeoutMs: number, need: "both" | keyof Fields): Promise<Fields> {
  return new Promise((resolve) => {
    const fields: Fields = { options: null, tool: null };
    let reg: ReturnType<Register> | undefined;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let done = false;
    const finish = () => {
      if (done) return;
      done = true;
      clearTimeout(timer);
      reg?.unregister();
      resolve(fields);
    };
    reg = register((details) => {
      if (done) return;
      if (typeof details?.strLaunchOptions === "string") fields.options = details.strLaunchOptions;
      if (typeof details?.strCompatToolName === "string") fields.tool = details.strCompatToolName;
      if ((need === "tool" || fields.options !== null) && (need === "options" || fields.tool !== null)) finish();
    });
    if (done) reg.unregister();
    else timer = setTimeout(finish, timeoutMs);
  });
}
