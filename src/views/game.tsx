import { ButtonItem, PanelSection, PanelSectionRow, ToggleField } from "@decky/ui";

import type { Candidate, ExeChoice, Report } from "../backend";
import { Choices } from "../controls";
import type { Flows } from "../flows";
import type { Act, Operation } from "../ops";
import { newerXeSS } from "../panel";
import { ResultRow, WorkRow } from "../progress";
import { Info } from "./info";

/** Per game: where OptiScaler goes, XMX for one game, newer XeSS. */
export function AdvancedGame(props: {
  r: Report;
  op: Operation;
  game: Flows;
  setExe: (choice: ExeChoice) => void;
  patcher: boolean;
  setPatcher: (v: boolean) => void;
  spoof: boolean;
  setSpoof: (v: boolean) => void;
  disabled: boolean;
  act: Act;
}) {
  const { r, game, setExe, patcher, setPatcher, spoof, setSpoof, disabled, act } = props;
  const latest = !!r.settings?.xess_latest;
  const id = r.appid;
  const compat = r.compat;
  const globalOn = !!r.global?.config.enabled;
  const xmxOn = !!r.settings?.xmx;
  const injectOn = !!r.settings?.inject;
  const inj = r.injection;
  const selected = inj?.selected;
  const choice = (c: Candidate) => ({ exe_dir: c.dir, exe: c.exe, stamp: c.stamp });
  const edit = (c: Candidate, usePatcher: boolean, useSpoof?: boolean) =>
    act("Updating OptiScaler…", () => game.reconfigure(id, choice(c), usePatcher, useSpoof), "game");
  const locked = disabled || !!r.running || !!r.pending_options;
  const pkg = r.package;
  const canXmx = r.support?.ok === true && !!pkg?.managed && !!pkg?.ready && r.route !== "manual";

  return (
    <PanelSection title="Game settings">
      {r.pending_options && <>
        <PanelSectionRow><ButtonItem layout="below" disabled={disabled || !!r.running}
          onClick={() => act("Retrying…", () => game.retry(id), "game")}>Retry launch options</ButtonItem></PanelSectionRow>
        {r.pending_options.kind === "on" && <PanelSectionRow><ButtonItem layout="below" disabled={disabled || !!r.running}
          onClick={() => act("Undoing…", () => game.undoPending(r), "game")}>Undo pending changes</ButtonItem></PanelSectionRow>}
      </>}
      {compat && (
        <PanelSectionRow>
          <ButtonItem layout="below" disabled={locked}
            onClick={() => act("Checking Proton…", () => game.restoreProton(id, compat), "game")}>
            Restore previous Proton ({compat.previous_name})
          </ButtonItem>
        </PanelSectionRow>
      )}
      {inj && inj.candidates.length > 0 && (
        <>
          <PanelSectionRow>
            <Choices
              label="Game executable"
              description={inj.plan ? `OptiScaler: ${inj.plan.api.toUpperCase()}${inj.plan.fakenvapi ? ", fakenvapi" : ""}${
                inj.plan.api === "dx11" ? ", D3D11 bridge" : ""}${inj.plan.profile ? " (known game)" : ""}.` : "Choose the game's executable again."}
              options={inj.candidates.map((c) => c.dir && c.dir !== "." ? `${c.dir}/${c.exe}` : c.exe)}
              value={inj.candidates.findIndex((c) => c.dir === selected?.dir && c.exe === selected.exe)}
              disabled={locked}
              select={(i) => {
                const c = inj.candidates[i];
                if (injectOn) edit(c, patcher);
                else setExe(choice(c));
              }}
            />
          </PanelSectionRow>
          <PanelSectionRow>
            <ToggleField
              label="OptiPatcher"
              description={
                inj.optipatcher_listed
                  ? "In OptiPatcher's list: DLSS appears without GPU spoofing."
                  : "Not in the plugin's list of OptiPatcher games."
              }
              checked={patcher}
              disabled={locked || !selected}
              onChange={(v) => injectOn && selected ? edit(selected, v, spoof) : setPatcher(v)}
            />
          </PanelSectionRow>
          <PanelSectionRow>
            <ToggleField
              label="GPU spoofing"
              description={`${inj.plan?.spoof ? "On" : "Off"} by default. ${inj.plan?.note ?? "Try this if the game hides DLSS on Intel GPUs."}`}
              checked={spoof}
              disabled={locked || !selected}
              onChange={(v) => injectOn && selected ? edit(selected, patcher, v) : setSpoof(v)}
            />
          </PanelSectionRow>
        </>
      )}
      {(!globalOn || xmxOn) && (
        <PanelSectionRow>
          <ToggleField
            label="XMX for this game only"
            description={
              xmxOn || canXmx
                ? "Uses this game's launch options instead of switching on XMX for every game."
                : r.route === "manual"
                  ? "The launch options run xess-xmx-linux's own wrapper; take it out first."
                  : !pkg?.managed || !pkg?.ready
                    ? "Set up xess-xmx-linux first."
                    : r.support?.reason
            }
            checked={xmxOn}
            disabled={locked || (!xmxOn && !canXmx)}
            onChange={(on) => act(on ? "Switching on…" : "Switching off…", () =>
              on ? game.gameOn(r, latest) : game.xmxOff(id), "game")}
          />
        </PanelSectionRow>
      )}
      {globalOn ? <Info label="Newer XeSS" desc={newerXeSS(r)} /> : (
        <PanelSectionRow>
          <ToggleField label="Newer XeSS" checked={latest}
            description={r.xess_latest?.allowed ? `Uses XeSS ${r.xess_target} when XMX for this game is on.` : r.xess_latest?.reason}
            disabled={disabled || !!r.pending_options || (!latest && !r.xess_latest?.allowed)}
            onChange={(v) => act("Saving…", () => game.saveLatest(id, v), "game")} />
        </PanelSectionRow>
      )}
      {props.op.source === "game" && <WorkRow op={props.op} />}
      {props.op.source === "game" && <ResultRow status={props.op.status} />}
    </PanelSection>
  );
}
