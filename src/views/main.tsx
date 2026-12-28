import { ToggleField } from "@decky/ui";
import type { ReactNode } from "react";
import type { CheckId, GlobalStatus } from "../backend";
import { Button, Row, Section, StatusMark, Strip, Tab } from "../controls";
import type { Operation, Source } from "../ops";
import { operations } from "../ops";
import { formatTimes, Game, injectionBlock } from "../panel";
import type { Badge } from "../subject";
import type { Actions } from "./actions";
import { defaultName } from "./drivers";

export type Destination = "default" | "changes" | "options";
export type Open = (target: Tab, destination?: Destination) => void;
export type Controls = {
  r: Game; g: GlobalStatus; actions: Actions; patcher: boolean; spoof: boolean;
  disabled: boolean; sharedLocked: boolean; open: Open;
};
export const checkNames: Record<CheckId, string> = {
  driver: "Driver", xmx: "XMX", proton: "Proton", upscaler: "Upscaler", run: "Last run",
};

export function nextLaunch(label: string, work: () => Promise<string | null>, source: Source = "game") {
  return operations.act(label, async () => {
    const result = await work();
    return result && `${result} · Next launch`;
  }, source);
}

export function relevant(r: Game) {
  return !!r.settings?.inject || (!r.has_xess && r.has_dlss_fsr && !r.files?.anticheat.length);
}

export function Replacement({ r, g, actions, disabled, sharedLocked, patcher, spoof }: Controls) {
  if (!relevant(r)) return null;
  const on = !!r.settings?.inject;
  const why = on ? undefined : injectionBlock(r, g);
  const needsTools = !on && !r.injection?.tools.optiscaler;
  return <ToggleField label="XeSS in place of DLSS/FSR" checked={on} description={why}
    disabled={disabled || !!r.running || !!r.pending_options || !!why || (needsTools && sharedLocked)}
    onChange={v => nextLaunch(v ? "Setting up XeSS…" : "Switching off…", () => actions.replacement(r, v, patcher, spoof), "inject")} />;
}

function ChecksLink({ r, open, busy }: { r: Game; open: Open; busy: boolean }) {
  const primary = r.checklist.find(row => row.id === r.card.primary);
  const compact = formatTimes(r.card.compact, r.card.times ?? r.last_run);
  return <Button className="xs-check-link" disabled={busy} action={() => open("Game settings")}>
    <span className="xs-marks">{r.checklist.map(row => {
      const name = row.id === "run" && r.running ? "This run" : checkNames[row.id];
      return <span key={row.id}><StatusMark label={name} state={row.state} />
        <span aria-hidden="true">{row.id === "upscaler" ? "Path" : row.id === "run" ? "Run" : name}</span></span>;
    })}</span>
    <span>{compact}</span>
    <span className="xs-line">View checks{primary?.action === "use_main" && " · Try Mesa main"}<span aria-hidden="true">›</span></span>
  </Button>;
}

export function MainSection({ r, g, name, badge, op, notes, open, actions, sharedLocked, loading, ...rest }: Omit<Controls, "r" | "g"> & {
  r: Game | null; g: GlobalStatus | null; name: string | null; badge: Badge; op: Operation; loading: boolean; notes: ReactNode;
}) {
  const overlay = !!r?.settings?.overlay;
  const conflict = !overlay && /(?:^|\s)MANGOHUD_CONFIG=\S/.test(r?.launch_options ?? "");
  const failed = g?.config.enabled && g.check?.ok === false;
  const timing = failed ? "Couldn't start · Check Diagnostics" : g?.restart_needed && g.active !== g.config.enabled ?
    `Now ${g.active ? "on" : "off"} → ${g.config.enabled ? "on" : "off"} after Game Mode restarts` : undefined;
  return <>
    {name && <div className="xs-line xs-game"><span>{name}</span>
      {badge && <span className="xs-badge">{badge === "last" ? "Last played" : badge}</span>}</div>}
    {r ? <ChecksLink r={r} open={open} busy={!!op.busy} /> : loading ? <div role="status">Reading settings…</div> :
      !name && <div>Choose a game to check XeSS.</div>}
    {notes}
    <Strip op={op} />
    <Section><span className="xs-line">Session<span className="xs-caption">After Game Mode restarts</span></span></Section>
    <ToggleField label="XMX for every game" checked={!!g?.config.enabled} description={timing}
      disabled={sharedLocked || !g} onChange={on => g && operations.act(on ? "Setting up XMX…" : "Switching off…",
        () => actions.session(g, on), "global")} />
    <Button className="xs-summary" disabled={!!op.busy} action={() => open("Installed", "default")}>
      <span>Default driver</span><span>{g && defaultName(g.defaults)} ›</span>
    </Button>
    {r && g && <>
      <Section><span className="xs-line">Game<span className="xs-caption">Next launch</span></span></Section>
      <Replacement {...rest} {...{ r, g, open, actions, sharedLocked }} />
      <ToggleField label="Upscaler overlay" checked={overlay}
        description={conflict ? "Conflicts with custom overlay settings" : undefined}
        disabled={rest.disabled || !!r.pending_options || conflict}
        onChange={on => nextLaunch("Changing overlay…", () => actions.game.overlay(r.appid, on), "overlay")} />
    </>}
    <div className="xs-nav"><Row>
      <Button disabled={!!op.busy} action={() => open("Games")}>{r ? "Games" : "Choose game"}</Button>
      <Button disabled={!!op.busy} action={() => open("Installed")}>Installed</Button>
    </Row></div>
  </>;
}
