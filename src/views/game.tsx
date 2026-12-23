import { Focusable, ToggleField } from "@decky/ui";

import type { Candidate, ExeChoice, Report } from "../backend";
import { Button, Card, Choices, Row } from "../controls";
import type { Flows } from "../flows";
import type { Act } from "../ops";
import { newerXeSS } from "../panel";

type Props = {
  r: Report; game: Flows; disabled: boolean; act: Act; unread: boolean;
  setExe: (choice: ExeChoice) => void;
  patcher: boolean; setPatcher: (v: boolean) => void;
  spoof: boolean; setSpoof: (v: boolean) => void;
};

function Upscaler({ r, game, setExe, patcher, setPatcher, spoof, setSpoof, disabled, act }: Props) {
  const inj = r.injection;
  const selected = inj?.selected;
  const plan = inj?.plan;
  const latest = !!r.settings?.xess_latest;
  const inject = !!r.settings?.inject;
  const locked = disabled || !!r.running || !!r.pending_options;
  const choice = (c: Candidate) => ({ exe_dir: c.dir, exe: c.exe, stamp: c.stamp });
  const edit = (c: Candidate, usePatcher: boolean, useSpoof?: boolean) =>
    act("Updating OptiScaler…", () => game.reconfigure(r.appid, choice(c), usePatcher, useSpoof), "game");

  return <Card title="Upscaler">
    {inj?.candidates.length ? <>
      <Choices label="Game executable"
        description={plan ? [plan.api.toUpperCase(), plan.profile && "Game profile", plan.fakenvapi && "fakenvapi",
          plan.api === "dx11" && "D3D11 bridge"].filter(Boolean).join(" · ") : "Choose the game executable again."}
        options={inj.candidates.map((c) => c.dir && c.dir !== "." ? `${c.dir}/${c.exe}` : c.exe)}
        value={inj.candidates.findIndex((c) => c.dir === selected?.dir && c.exe === selected.exe)}
        disabled={locked} select={(i) => {
          const c = inj.candidates[i];
          if (inject) edit(c, patcher);
          else setExe(choice(c));
        }} />
      <ToggleField label="OptiPatcher" checked={patcher} disabled={locked || !selected}
        description={`${patcher ? "On" : "Off"} · ${inj.optipatcher_listed ? "Shows DLSS without GPU spoofing" : "Game not on the OptiPatcher list"}`}
        onChange={(v) => inject && selected ? edit(selected, v, spoof) : setPatcher(v)} />
      <ToggleField label="GPU spoofing" checked={spoof} disabled={locked || !selected}
        description={`${spoof ? "On" : "Off"}${plan?.spoof === spoof ? " by default" : ""} · ${plan?.note ?? "Try this if the game hides DLSS on Intel GPUs."}`}
        onChange={(v) => inject && selected ? edit(selected, patcher, v) : setSpoof(v)} />
    </> : <div className="xs-muted">Game executable not found.</div>}
    <div className="xs-divider">
      {r.global?.config.enabled ? <div className="xs-setting">Newer XeSS<div className="xs-muted">{newerXeSS(r)}</div></div>
        : <ToggleField label="Newer XeSS" checked={latest}
          description={r.xess_latest?.allowed ? `${latest ? "On" : "Off"} · XeSS ${r.xess_target} with per-game XMX` : r.xess_latest?.reason}
          disabled={disabled || !!r.pending_options || (!latest && !r.xess_latest?.allowed)}
          onChange={(v) => act("Saving…", () => game.saveLatest(r.appid, v), "game")} />}
    </div>
  </Card>;
}

function Compatibility({ r, game, disabled, act, unread }: Props) {
  const { appid: id, compat, pending_options: pending, package: pkg } = r;
  const currentName = compat && r.proton?.configured === compat.set ? compat.set_name : undefined;
  const proton = (currentName || r.proton_files?.name || r.proton?.name || "Steam default").replace("Proton - Experimental", "Proton Experimental");
  const locked = disabled || !!r.running || !!pending;
  const xmx = !!r.settings?.xmx;
  const canXmx = r.support?.ok === true && !!pkg?.managed && !!pkg.ready && r.route !== "manual";
  const source = xmx || canXmx ? `${xmx ? "On" : "Off"} · Applies only to this game's launch options`
    : r.route === "manual" ? "Remove the manual XMX wrapper first."
    : !pkg?.managed || !pkg.ready ? "Set up xess-xmx-linux in Diagnostics first." : "Check driver support in Diagnostics.";

  return <Card title="Compatibility">
    <div className="xs-setting">
      <span className="xs-muted">Current Proton</span>
      <strong>{proton}</strong>
      {compat && <span className="xs-muted">Previous: {compat.previous_name}</span>}
    </div>
    {compat ? <Button disabled={locked} action={() => act("Checking Proton…", () => game.restoreProton(id, compat), "game")}>
      Restore previous Proton
    </Button> : proton !== "Proton Experimental" && <Button disabled={locked}
      action={() => act("Changing Proton…", () => game.useExperimental(id), "game")}>Use Proton Experimental</Button>}
    <div className="xs-divider">
      {r.global?.config.enabled ? <div className="xs-setting">XMX for every game
        <div className="xs-muted">{r.global.active ? "Active for this game" : "Not active yet · Check Quick Access"}</div>
      </div> : <ToggleField label="XMX for this game only" description={source} checked={xmx}
        disabled={locked || (!xmx && !canXmx)} onChange={(on) => act(on ? "Switching on…" : "Switching off…", () =>
          on ? game.gameOn(r, !!r.settings?.xess_latest) : game.xmxOff(id), "game")} />}
    </div>
    <div className="xs-setting">Launch options
      <div className="xs-muted">{pending ? "Not confirmed by Steam" : unread ? "Steam did not answer" :
        r.options_problems?.length ? "Check Diagnostics" : r.route === "plugin" ? "Set by XeSS" : "No changes pending"}</div>
    </div>
    {pending && <Row>
      <Button disabled={disabled || !!r.running} action={() => act("Retrying…", () => game.retry(id), "game")}>Retry</Button>
      {pending.kind === "on" && <Button disabled={disabled || !!r.running}
        action={() => act("Undoing…", () => game.undoPending(r), "game")}>Undo</Button>}
    </Row>}
    {r.running && <div className="xs-muted xs-divider">Close the game to edit locked settings.</div>}
  </Card>;
}

export function GameSettings(props: Props) {
  return <Focusable flow-children="row" className="xs-columns">
    <Upscaler {...props} /><Compatibility {...props} />
  </Focusable>;
}
