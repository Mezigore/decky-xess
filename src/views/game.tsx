import { ToggleField } from "@decky/ui";
import { useLayoutEffect, useRef, useState } from "react";
import type { Candidate, CheckId, ComponentId, ExeChoice, Fix } from "../backend";
import { Button, Card, Choices, Disclosure, Group, Segments, StatusMark } from "../controls";
import { operations } from "../ops";
import { clock, formatTimes, injectionBlock, newerXeSS, runInterval, xmxBlock } from "../panel";
import { components } from "./actions";
import { Drivers } from "./drivers";
import { checkNames, Controls, nextLaunch, relevant, Replacement } from "./main";

type Props = Controls & {
  refresh: () => void; loading: boolean;
  setExe: (choice: ExeChoice) => void; setPatcher: (v: boolean) => void; setSpoof: (v: boolean) => void;
};

function FrameGeneration({ r, g, actions, disabled, sharedLocked }: Controls) {
  const fg = r.settings?.fg ?? 0;
  const why = r.settings?.inject ? "Off during replacement" : !r.fg?.route ? "No XeSS-FG or FSR 3.1"
    : r.fg.route === "fsr" && r.files?.anticheat.length ? "Protected files" : xmxBlock(r, g);
  if (why && !fg) return <div className="xs-muted xs-feature">Frame generation · {why}</div>;
  const value = fg ? `${fg}×` : "Off";
  return <>
    <div className="xs-line">Frame generation<span className="xs-muted">{r.fg?.route === "fsr" ? "Via FSR" : "XeSS-FG"}</span></div>
    <Segments labels={why || (r.fg?.single && sharedLocked) ? fg ? ["Off", value] : ["Off"] : ["Off", "2×", "3×", "4×"]}
      value={value} disabled={disabled || !!r.running || !!r.pending_options}
      select={v => nextLaunch("Saving…", () => actions.game.frameGeneration(r.appid, v === "Off" ? 0 : parseInt(v, 10)), "fg")} />
  </>;
}

type Picker = "driver" | "executable" | "spoof";
function ReplacementSettings({ props, picker, close }: { props: Props; picker?: Picker; close: () => void }) {
  const { r, actions, patcher, spoof, setExe, setPatcher, setSpoof, disabled } = props;
  const inj = r.injection;
  const selected = inj?.selected;
  const plan = inj?.plan;
  const inject = !!r.settings?.inject;
  const locked = disabled || !!r.running || !!r.pending_options;
  const choice = (c: Candidate) => ({ exe_dir: c.dir, exe: c.exe, stamp: c.stamp });
  const edit = (c: Candidate, usePatcher: boolean, useSpoof?: boolean) =>
    nextLaunch("Updating OptiScaler…", () => actions.game.reconfigure(r.appid, choice(c), usePatcher, useSpoof));
  const jump = picker === "executable" || picker === "spoof";
  return <Disclosure key={picker} title="Replacement settings" initiallyOpen={jump} focus={jump} onClose={close}>
    {!inject && <div className="xs-muted">Used when you turn on replacement.</div>}
    {inj?.candidates.length ? <>
      <Choices label="Game executable"
        description={plan ? [plan.api_text ?? plan.api.toUpperCase(), plan.profile && "Game profile",
          plan.dx11 && (inj.bridge ? "DX11 ready" : "DX11 bridge required")].filter(Boolean).join(" · ") : "Choose the game executable again."}
        options={inj.candidates.map(c => c.dir && c.dir !== "." ? `${c.dir}/${c.exe}` : c.exe)}
        value={inj.candidates.findIndex(c => c.dir === selected?.dir && c.exe === selected.exe)}
        disabled={locked} select={i => {
          const c = inj.candidates[i];
          if (inject) edit(c, patcher);
          else setExe(choice(c));
        }} />
      <ToggleField label="OptiPatcher" checked={patcher} disabled={locked || !selected}
        description={inj.optipatcher_listed ? "Shows DLSS without GPU spoofing" : "Game not on the OptiPatcher list"}
        onChange={v => inject && selected ? edit(selected, v, spoof) : setPatcher(v)} />
      <ToggleField label="GPU spoofing" checked={spoof} disabled={locked || !selected}
        description="Try this if the game hides DLSS on Intel GPUs."
        onChange={v => inject && selected ? edit(selected, patcher, v) : setSpoof(v)} />
    </> : <div className="xs-muted">Couldn't find the game executable.</div>}
  </Disclosure>;
}

const { act } = operations;
type FixButton = { label: string; run: () => void; disabled?: boolean };
function fixes(props: Props, show: (picker: Picker) => void) {
  const { r, g, actions, patcher, spoof, open, disabled, sharedLocked } = props;
  const { game } = actions;
  const locked = disabled || !!r.running;
  const blocked = locked || !!r.pending_options;
  const review = () => open("Installed", "options");
  const buttons: Record<Exclude<Fix, `repair:${ComponentId}`>, FixButton> = {
    refresh: { label: "Retry", run: props.refresh, disabled: props.loading },
    drivers: { label: "Choose driver", run: () => show("driver") },
    default_driver: { label: "Change default", run: () => open("Installed", "default") },
    use_main: { label: "Use Mesa main", disabled: blocked, run: () => act("Changing driver…", () => actions.pin(r, "main"), "game") },
    restart: { label: "Restart Game Mode", disabled: sharedLocked, run: () => act("Restarting…", actions.flows.restart) },
    enable_xmx: { label: "Turn on XMX", disabled: sharedLocked, run: () => act("Setting up XMX…", () => actions.session(g, true), "global") },
    experimental: { label: "Use Proton Experimental", disabled: blocked, run: () => nextLaunch("Changing Proton…", () => game.useExperimental(r.appid)) },
    repair_proton: { label: "Repair Proton setup", disabled: sharedLocked || blocked, run: () => act("Repairing Proton…", () => actions.repairProton(r), "game") },
    retry_options: { label: "Retry launch options", disabled: locked, run: () => nextLaunch("Retrying…", () => game.retry(r.appid)) },
    review_options: { label: "Review launch options", run: review },
    choose_exe: { label: "Choose executable", run: () => show("executable") },
    enable_replacement: { label: "Turn on replacement", disabled: blocked || !!injectionBlock(r, g) || (sharedLocked && !r.injection?.tools.optiscaler),
      run: () => nextLaunch("Setting up XeSS…", () => actions.replacement(r, true, patcher, spoof), "inject") },
    disable_replacement: { label: "Turn off replacement", disabled: blocked, run: () => nextLaunch("Switching off…", () =>
      r.settings?.inject ? game.injectOff(r.appid) : game.frameGeneration(r.appid, 0), "inject") },
    repair_replacement: { label: "Repair replacement", disabled: blocked, run: () => act("Repairing replacement…", () => actions.repairReplacement(r), "game") },
    disable_fg: { label: "Turn off frame generation", disabled: blocked, run: () => nextLaunch("Switching off…", () => game.frameGeneration(r.appid, 0), "fg") },
    review_spoof: { label: "Review GPU spoofing", run: () => show("spoof") },
    diagnostics: { label: "View diagnostics", run: () => open("Diagnostics") },
  };
  return (fix: Fix): FixButton => {
    if (fix in buttons) return buttons[fix as keyof typeof buttons];
    const id = fix.slice("repair:".length) as ComponentId;
    const name = { ...components, igc: "compiler", ffx: "loader" }[id];
    return { label: `Repair ${name}`, disabled: sharedLocked,
      run: () => act(`Repairing ${name}…`, () => actions.repair(id), "package") };
  };
}

export function GameSettings(props: Props) {
  const { r, g, disabled, actions, open, loading } = props;
  const [picker, setPicker] = useState<Picker>();
  const root = useRef<HTMLDivElement>(null);
  const restore = useRef<CheckId | null>(r.card.primary);
  const focus = (id: CheckId, afterChange: boolean) => {
    const row = (key: CheckId) => root.current?.querySelector<HTMLElement>(`[data-check="${key}"]`);
    const button = (key: CheckId) => row(key)?.querySelector<HTMLButtonElement>("button:not(:disabled)");
    const target = button(id) ?? (afterChange ? button(r.card.primary) ?? root.current?.querySelector<HTMLButtonElement>(".xs-check button:not(:disabled)") : row(id));
    (target ?? root.current?.querySelector<HTMLButtonElement>(".xs-columns button"))?.focus();
  };
  const first = useRef(true);
  useLayoutEffect(() => {
    if (loading || !restore.current || picker) return;
    focus(restore.current, !first.current);
    first.current = false;
    restore.current = null;
  }, [loading, r, picker]);
  const close = () => setPicker(undefined);
  const buttonFor = fixes(props, setPicker);
  const used = new Set<Fix>();
  const xmx = !!r.settings?.xmx;
  const locked = disabled || !!r.running || !!r.pending_options;
  const canXmx = r.support?.ok && r.package?.managed && r.package.ready && r.route !== "manual";
  const latest = !!r.settings?.xess_latest;
  return <div className="xs-stack xs-settings" ref={root}>
    <Card title="Checks" action={r.checked_at && <span className="xs-caption">Setup checked {clock(r.checked_at)}</span>}>
      {r.checklist.map(row => {
        const { id, action, state } = row;
        const run = id === "run";
        const label = run && r.running ? "This run" : checkNames[id];
        const time = !run ? "" : r.running ? (r.running_since ? `since ${clock(r.running_since)}` : "") :
          state === "pending" ? "" : runInterval(r.last_run);
        const fix = action && !used.has(action) ? buttonFor(action) : null;
        if (action) used.add(action);
        const text = formatTimes(row.text, r.last_run);
        const detail = row.detail && formatTimes(row.detail, r.last_run);
        return <div key={id} data-check={id} className={`xs-check${run ? " xs-run" : ""}`} tabIndex={-1}>
          <StatusMark state={state} />
          <div><strong>{label}</strong>{time && <div className="xs-muted">{time}</div>}</div>
          <div>{text}{detail && <div className="xs-log xs-evidence">{detail}</div>}
            {action === "enable_replacement" && <div className="xs-muted">{injectionBlock(r, g)}</div>}
          </div>
          {fix && <Button disabled={fix.disabled || loading} label={`${label}, ${state}, ${text} ${detail ?? ""} ${fix.label}`}
            action={() => { restore.current = id; fix.run(); }}>{fix.label}</Button>}
        </div>;
      })}
    </Card>
    <Group flow-children="row" className="xs-columns">
      <Card title="Driver for this game" action={<span className="xs-caption">Next launch</span>}>
        <Drivers key={String(picker === "driver")} r={r} defaults={g.defaults} actions={actions} disabled={locked}
          initiallyOpen={picker === "driver"} onClose={close} review={() => open("Installed", "options")} />
        <Button className="xs-summary" action={() => open("Installed", "default")}>Change default for all games <span>›</span></Button>
        <Button className="xs-summary" action={() => open("Installed", "changes")}>Changes to this game <span>›</span></Button>
        {(xmx || (!g.config.enabled && canXmx)) && <ToggleField label="XMX for this game only" checked={xmx} disabled={locked}
          onChange={on => nextLaunch("Saving…", () => on ? actions.game.gameOn(actions.editable(r), latest) : actions.game.xmxOff(r.appid))} />}
      </Card>
      <Card title="Upscaling" action={<span className="xs-caption">Next launch</span>}>
        <Replacement {...props} />
        {(relevant(r) || picker === "spoof" || picker === "executable") && <ReplacementSettings props={props} picker={picker} close={close} />}
        <FrameGeneration {...props} />
        {r.has_xess && (g.config.enabled ? r.xess_latest?.allowed && <div className="xs-muted">{newerXeSS(r)}</div>
          : (latest || (xmx && r.xess_latest?.allowed)) && <ToggleField label="Newer XeSS" checked={latest} disabled={locked}
            description={`XeSS ${r.xess_target} with per-game XMX`}
            onChange={on => nextLaunch("Saving…", () => actions.game.saveLatest(r.appid, on))} />)}
      </Card>
    </Group>
  </div>;
}
