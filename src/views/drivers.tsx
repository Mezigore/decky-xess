import { Focusable } from "@decky/ui";
import { useLayoutEffect, useRef, useState } from "react";
import { driverChoices, type Defaults, type GameChoice, type Option } from "../backend";
import { operations, useRefresh } from "../controller";
import { Button, Group, StatusMark } from "../controls";
import type { Game } from "../panel";
import { readLaunchOptions } from "../steam";
import { Actions, driverName, driverNames, inherited } from "./actions";

export function defaultName(d: Defaults) {
  return d.saved ? driverNames[d.selected] : `${driverNames[d.selected]} proposed`;
}

function support(choice?: Option) {
  if (!choice?.available) return <><StatusMark state="neutral" /> {choice ? "Not installed" : "XMX unknown"}</>;
  if (choice.xmx === null) return <><StatusMark state="neutral" /> XMX unknown</>;
  return choice.xmx ? <><StatusMark state="pass" /> XMX supported</> : <><StatusMark state="fail" /> No XMX</>;
}

type Props = { r?: Game; defaults: Defaults; actions: Actions; disabled: boolean; initiallyOpen?: boolean;
  review?: () => void; onClose?: () => void };

export function Drivers({ r, defaults, actions, disabled, initiallyOpen, review, onClose }: Props) {
  const [open, setOpen] = useState(!!initiallyOpen);
  const [attempt, setAttempt] = useState(0);
  const root = useRef<HTMLDivElement>(null);
  const id = r?.appid ?? null;
  const request = useRefresh(`${id}:${open}:${attempt}:${operations.snapshot().revision}`, async () => {
    if (!open) return null;
    const options = id === null ? null : await readLaunchOptions(id, 3000, true);
    const result = await driverChoices(id, options);
    if ("error" in result) throw new Error(result.error);
    if (id !== null && result.game?.appid !== id) throw new Error("Couldn't read the selected game's driver.");
    return result;
  });
  const p = request?.value;
  const state = p?.game ?? r?.driver_state;
  const d = p?.defaults ?? defaults;
  const owner = state && { steam: "Set in Steam", plugin: "This game", inherited: "Default", unknown: "Check launch options" }[state.owner];
  const selected = r ? state?.selected : d.selected;
  const title = r ? [driverName(state?.effective), owner].filter(Boolean).join(" · ") : `Default driver for all games · ${defaultName(d)}`;
  const proposed = p?.choices.find(c => c.id === d.selected);
  const close = () => {
    setOpen(false);
    root.current?.querySelector("button")?.focus();
    onClose?.();
  };
  useLayoutEffect(() => {
    if (!open || !request) return;
    const el = root.current;
    (el?.querySelector<HTMLButtonElement>(".xs-selected:not(:disabled)") ?? el?.querySelector("button"))?.focus();
  }, [open, request]);

  const option = (key: GameChoice, label: string, choice?: Option, source?: string) => {
    const active = selected === key;
    const unavailable = key !== "default" && (!choice?.available || choice.xmx !== true);
    const detail = [source, choice?.reason !== "Not installed" && choice?.reason].filter(Boolean).join(" · ");
    return <Button key={key} className="xs-option" active={active} disabled={disabled || unavailable || !!state?.blocked}
      action={async () => {
        if (active && (r || d.saved)) return close();
        await operations.act("Changing driver…", () => r ? actions.pin(r, key) : actions.setDefault(choice!), r ? "game" : "global");
        close();
      }}>
      <span className="xs-option-name">{active ? "●" : "○"} {label}{r && active && state?.owner === "steam" && ` · ${owner}`}</span>
      <span>{support(choice)}</span>
      {detail && <span className="xs-muted">{detail}</span>}
    </Button>;
  };
  const base = p && inherited(p);
  return <Focusable ref={root} flow-children="column" className="xs-stack" onCancel={e => {
    if (open) { e.stopPropagation(); close(); }
  }}>
    <Button className="xs-summary" action={() => open ? close() : setOpen(true)}>
      <span>{title}</span><span aria-hidden="true">{open ? "⌄" : "›"}</span>
    </Button>
    {!r && (!d.saved || d.restart_needed || open) && <div className="xs-muted">Now: {driverName(d.active)}
      {d.restart_needed ? ` → After restart: ${proposed ? driverName(proposed) : driverNames[d.selected]}` : open && " · Changes apply after Game Mode restarts"}</div>}
    {open && (!p ? request?.error ? <Button action={() => setAttempt(n => n + 1)}>Couldn't read drivers. Retry</Button>
      : <div className="xs-muted">Checking drivers…</div> : <Group flow-children="column" className="xs-stack">
      {!r && !d.saved && !proposed?.available && <div>Mesa main isn't installed. Choose another default.</div>}
      {state?.blocked && <><div className="xs-muted">{state.blocked}</div>
        {review && <Button action={review}>Review launch options</Button>}</>}
      {r && option("default", `Use default · ${driverName(base)}`, p.choices.find(c => c.id === base?.id))}
      {selected === "custom" && <div>● {driverName(r ? state?.effective : d.active)} · {r ? "Set in Steam" : "Saved default"}</div>}
      {p.choices.map(c => option(c.id, driverName(c), c, c.id === "main" ?
        `${c.source === "~/mesa-main-c3d4571" ? "David's build · " : ""}${c.source} · Development build` :
        c.id === "system" ? `${c.source}'s driver` : `From ${c.source}`))}
    </Group>)}
  </Focusable>;
}
