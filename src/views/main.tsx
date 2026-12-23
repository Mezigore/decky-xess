import { ToggleField } from "@decky/ui";
import { useEffect, useRef } from "react";

import type { GlobalStatus, Report } from "../backend";
import { Button, Header, Row, Section, Segments, Strip, Tab } from "../controls";
import type { Flows } from "../flows";
import type { Act, Operation } from "../ops";
import { injectionBlock, Step, xmxBlock } from "../panel";
import type { Badge } from "../subject";

type GameProps = { r: Report; g: GlobalStatus; game: Flows; disabled: boolean; act: Act };

function FrameGeneration({ r, g, game, disabled, act }: GameProps) {
  const fg = r.settings?.fg ?? 0;
  const why = r.settings?.inject ? "not with XeSS in place of DLSS/FSR"
    : !r.fg?.route ? "No XeSS-FG or FSR 3.1"
    : r.fg.route === "fsr" && r.files?.anticheat.length ? "Protected files"
    : xmxBlock(r, g);
  if (why && !fg) return <div className="xs-muted xs-feature">{r.settings?.inject
    ? `Frame generation: ${why}` : `Frame generation off · ${why}`}</div>;
  const value = fg ? `${fg}×` : "Off";
  return <>
    <div className="xs-line xs-fg">Frame generation
      <span className="xs-muted">{r.running ? "Locked in game" : r.fg?.route === "fsr" ? "Via FSR" : r.fg?.route && "XeSS-FG"}</span>
    </div>
    <Segments labels={why ? ["Off", value] : ["Off", "2×", "3×", "4×"]} value={value}
      disabled={disabled || !!r.running} select={(label) => act("Saving…", () =>
        game.frameGeneration(r.appid, label === "Off" ? 0 : parseInt(label, 10)), "fg")} />
    {why && <div className="xs-muted">{why}</div>}
  </>;
}

type ReplacementProps = GameProps & { patcher: boolean; spoof: boolean };

function Replacement({ r, g, game, disabled, act, patcher, spoof }: ReplacementProps) {
  const inject = !!r.settings?.inject;
  if (r.has_xess && !inject) return null;
  const why = !inject && injectionBlock(r, g);
  if (why) {
    const protection = r.files?.anticheat;
    const reason = protection?.length ? (protection.some((a) => a.name === "scan incomplete") ? "Scan incomplete" : "Anti-cheat detected")
      : !r.has_dlss_fsr ? "No DLSS or FSR" : r.settings?.fg ? "Frame generation is on" : why;
    return <div className="xs-muted xs-feature">Replacement off · {reason}</div>;
  }
  const inputs = r.card?.inputs;
  const menu = inputs?.dlss && !inputs.fsr ? "DLSS" : inputs?.fsr && !inputs.dlss ? "FSR" : "DLSS or FSR";
  const hint = r.running ? "Close the game to change" : inject ? `Choose ${menu} in game` : "Use the game's upscaler";
  return <ToggleField label="XeSS in place of DLSS/FSR" checked={inject}
    description={`${inject ? "On" : "Off"} · ${hint}`} disabled={disabled || !!r.running}
    onChange={(on) => act(on ? "Setting up XeSS…" : "Switching off…", () =>
      on ? game.injectOn(r, patcher, spoof) : game.injectOff(r.appid), "inject")} />;
}

function GameControls(props: ReplacementProps) {
  const { r, g, game, disabled, act } = props;
  const overlay = !!r.settings?.overlay;
  // An existing override still needs its off control, even if the session now blocks setup.
  const blocked = r.card?.state !== "none" && !r.settings?.inject && !r.settings?.fg &&
    (g.restart_needed || (!g.active && !r.settings?.xmx));
  const conflict = !overlay && /(?:^|\s)MANGOHUD_CONFIG=\S/.test(r.launch_options);
  return <>
    <Section>Game</Section>
    {blocked ? <div className="xs-muted xs-feature">{g.restart_needed ? "Game options after the restart" : "Game options after XMX is on"}</div>
      : <Replacement {...props} />}
    <ToggleField label="Upscaler overlay" checked={overlay}
      description={conflict ? "Off · Conflicts with custom overlay settings" : `${overlay ? "On" : "Off"} · Applies next launch`}
      disabled={disabled || conflict} onChange={(on) => act("Changing overlay…", () => game.overlay(r.appid, on), "overlay")} />
    {!blocked && <FrameGeneration r={r} g={g} game={game} disabled={disabled} act={act} />}
  </>;
}

function sessionLine(g: GlobalStatus | null, choice: number, r: Report | null) {
  if (!g) return "Checking session…";
  const driver = g.choices[choice];
  if (g.config.enabled && g.check?.ok === false) return "Not active · See Diagnostics";
  if (g.restart_needed) return `Restart needed to switch ${g.config.enabled ? "on" : "off"}`;
  if (g.active) return driver?.mesa ? `Active · Mesa ${driver.mesa}` : "Active";
  if (r?.settings?.xmx) return "Off · XMX on for this game only";
  if (!driver?.supported) return "Off · Choose a driver in Diagnostics";
  if (r?.launch_block) return "Off · Required for this game";
  return "Off · XeSS uses DP4a";
}

export function MainSection(props: {
  r: Report | null; g: GlobalStatus | null; choice: number; running: string | null;
  name: string | null; badge: Badge; readOnly: boolean;
  flows: Flows; game: Flows; patcher: boolean; spoof: boolean;
  op: Operation; step: Step; disabled: boolean; act: Act;
  open: (target: Tab) => void;
}) {
  const { r, g, choice, running, flows, game, patcher, spoof, op, step, disabled, act, open } = props;
  const recoveryFocused = useRef(false);
  const navigation = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (step.action || !recoveryFocused.current) return;
    recoveryFocused.current = false;
    if (document.activeElement === document.body) navigation.current?.querySelector<HTMLElement>("button:not(:disabled)")?.focus();
  }, [step.action]);

  return <>
    <Header r={r} g={g} step={step} name={props.name} badge={props.badge} readOnly={props.readOnly} />
    <Strip op={op} />
    {step.action && <div onFocusCapture={() => { recoveryFocused.current = true; }}
      onBlurCapture={(e) => { if (e.relatedTarget) recoveryFocused.current = false; }}>
      {step.action === "restart" ? (
        <Button className="xs-accent" disabled={disabled || !!running} action={() => act("Restarting…", flows.restart)}>Restart Game Mode</Button>
      ) : step.action === "experimental" && r ? (
        <Button className="xs-accent" disabled={disabled || !!r.pending_options || !!r.running}
          action={() => act("Changing Proton…", () => game.useExperimental(r.appid))}>Use Proton Experimental</Button>
      ) : r && (
        <Button className="xs-accent" disabled={disabled || !!r.running}
          action={() => act("Retrying…", () => game.retry(r.appid))}>Retry launch options</Button>
      )}
    </div>}
    <Section>Session</Section>
    <ToggleField label="XMX for every game" checked={!!g?.config.enabled}
      description={sessionLine(g, choice, r) + (running ? " · Locked in game" : "")}
      disabled={disabled || !g || !!running || (!g.config.enabled && !g.choices[choice]?.supported)}
      onChange={(on) => g && act(on ? "Setting up XMX…" : "Switching off…", () =>
        on ? flows.globalOn(g, choice) : flows.xmxOff(), "global")} />
    {r?.found && g && <GameControls r={r} g={g} game={game} patcher={patcher} spoof={spoof}
      disabled={disabled || !!r.pending_options} act={act} />}
    <div className="xs-nav" ref={navigation}>
      <Row>
        <Button disabled={!!op.busy || !r?.found} action={() => open("Game settings")}>Game settings</Button>
        <Button disabled={!!op.busy} action={() => open("Diagnostics")}>Diagnostics</Button>
      </Row>
      <Button className="xs-link" disabled={!!op.busy} action={() => open("Games")}>Choose another game</Button>
    </div>
  </>;
}
