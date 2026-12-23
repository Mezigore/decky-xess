import { ButtonItem, PanelSection, PanelSectionRow, ToggleField } from "@decky/ui";

import type { Candidate, ExeChoice, Report } from "../backend";
import { PanelDropdown } from "../dropdown";
import type { Flows } from "../flows";
import type { Act, Operation } from "../ops";
import { newerXeSS, xmxBlock } from "../panel";
import { ResultRow, WorkRow } from "../progress";
import { Info } from "./info";

const FG_OPTIONS = [
  { data: 0, label: "No override" },
  { data: 2, label: "2×" },
  { data: 3, label: "3×" },
  { data: 4, label: "4×" },
];

/** Advanced, per game: where OptiScaler goes, XMX for one game, frame generation, newer XeSS. */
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
  const fg = r.settings?.fg ?? 0;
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
  const fgBlock = injectOn ? "Switch off XeSS in place of DLSS/FSR first."
    : !r.fg?.route ? r.fg?.text ?? "No compatible frame generation found."
    : r.fg.route === "fsr" && r.files?.anticheat.length ? "Game files protected or scan incomplete."
    : xmxBlock(r);

  return (
    <PanelSection title="This game">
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
            <PanelDropdown
              label="Game executable"
              description={inj.plan ? `OptiScaler: ${inj.plan.api.toUpperCase()}${inj.plan.fakenvapi ? ", fakenvapi" : ""}${
                inj.plan.api === "dx11" ? ", D3D11 bridge" : ""}${inj.plan.profile ? " (known game)" : ""}.` : "Choose the game's executable again."}
              rgOptions={inj.candidates.map((c, i) => ({ data: i, label: c.dir && c.dir !== "." ? `${c.dir}/${c.exe}` : c.exe }))}
              selectedOption={inj.candidates.findIndex((c) => c.dir === selected?.dir && c.exe === selected.exe)}
              disabled={locked}
              onChange={(o) => {
                const c = inj.candidates[o.data as number];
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
      <PanelSectionRow>
        <PanelDropdown
          label="Frame generation"
          description={fgBlock ?? r.fg?.text}
          rgOptions={fgBlock ? FG_OPTIONS.filter((o) => !o.data || o.data === fg) : FG_OPTIONS}
          selectedOption={fg}
          disabled={locked || (fg === 0 && !!fgBlock)}
          onChange={(o) => o.data !== fg && act("Saving…", () => game.frameGeneration(id, o.data as number), "fg")}
        />
      </PanelSectionRow>
      {props.op.source === "fg" && <WorkRow op={props.op} />}
      {globalOn ? <Info label="Newer XeSS" desc={newerXeSS(r)} /> : (
        <PanelSectionRow>
          <ToggleField label="Newer XeSS" checked={latest}
            description={r.xess_latest?.allowed ? `Uses XeSS ${r.xess_target} when XMX for this game is on.` : r.xess_latest?.reason}
            disabled={disabled || !!r.pending_options || (!latest && !r.xess_latest?.allowed)}
            onChange={(v) => act("Saving…", () => game.saveLatest(id, v), "game")} />
        </PanelSectionRow>
      )}
      {props.op.source === "game" && <WorkRow op={props.op} />}
      {(props.op.source === "game" || props.op.source === "fg") && <ResultRow status={props.op.status} />}
    </PanelSection>
  );
}
