import { ButtonItem, Field, Focusable, PanelSection, PanelSectionRow, ToggleField } from "@decky/ui";
import { useEffect, useRef } from "react";

import type { GlobalStatus, Report } from "../backend";
import type { Flows } from "../flows";
import type { Act, Operation } from "../ops";
import { injectionBlock, Step } from "../panel";
import { ResultRow, WorkRow } from "../progress";

/** Keep all three controls mounted while reading the game. Recovery always follows them. */
export function MainSection(props: {
  r: Report | null;
  g: GlobalStatus | null;
  choice: number;
  running: string | null;
  flows: Flows;
  game: Flows;
  patcher: boolean;
  spoof: boolean;
  op: Operation;
  step: Step;
  advanced: boolean;
  focusAdvanced: () => void;
  disabled: boolean;
  status: string | null;
  act: Act;
}) {
  const { r, g, choice, running, flows, game, patcher, spoof, op, step, disabled, status, act } = props;
  const injectOn = !!r?.settings?.inject;
  const overlayOn = !!r?.settings?.overlay;
  const injectWhy = r?.found && g && !injectOn ? injectionBlock(r, g) : undefined;
  const gameDisabled = disabled || !r?.found || !!r.pending_options;
  const conflict = !overlayOn && /(?:^|\s)MANGOHUD_CONFIG=\S/.test(r?.launch_options ?? "");
  const advancedWork = props.advanced && (((op.source === "game" || op.source === "fg") && r?.found) ||
    ((op.source === "package" || op.source === "tools") && g) || op.source === "plugin" || op.source === "cleanup");
  const recoveryFocused = useRef(false);
  useEffect(() => {
    if (step.action || !recoveryFocused.current) return;
    recoveryFocused.current = false;
    // Steam normally picks the next control itself. Only intervene if it lost the focused row.
    if (document.activeElement === document.body) props.focusAdvanced();
  }, [step.action]);

  return (
    <PanelSection>
      <PanelSectionRow>
        <Field focusable={false} padding="standard" label={<span>
          <span aria-hidden="true" style={{ color: step.state === "active" || step.state === "ready" ? "#6bd66b"
            : step.state === "blocked" || step.state === "failed" ? "#ff8080" : "#b6bdc6" }}>●&nbsp;</span>{step.text}
        </span>} />
      </PanelSectionRow>
      <PanelSectionRow>
        <ToggleField label="XMX for every game" checked={!!g?.config.enabled}
          disabled={disabled || !g || !!running}
          onChange={(on) => g && act(on ? "Setting up XMX…" : "Switching off…", () =>
            on ? flows.globalOn(g, choice) : flows.xmxOff(), "global")} />
      </PanelSectionRow>
      {op.source === "global" && <WorkRow op={op} />}
      <PanelSectionRow>
        <ToggleField label="XeSS in place of DLSS/FSR" checked={injectOn}
          description={injectWhy === step.text || step.action || r?.running ? undefined : injectWhy}
          disabled={gameDisabled || !!r?.running || !!injectWhy}
          onChange={(on) => r && act(on ? "Setting up XeSS…" : "Switching off…", () =>
            on ? game.injectOn(r, patcher, spoof) : game.injectOff(r.appid), "inject")} />
      </PanelSectionRow>
      {op.source === "inject" && <WorkRow op={op} />}
      <PanelSectionRow>
        <ToggleField label="Upscaler overlay" checked={overlayOn}
          description={conflict ? "Remove MANGOHUD_CONFIG from the game's launch options first."
            : "Shown from the next launch; switch it off here to hide it."}
          disabled={gameDisabled || conflict}
          onChange={(on) => r && act("Changing overlay…", () => game.overlay(r.appid, on), "overlay")} />
      </PanelSectionRow>
      {op.source === "overlay" && <WorkRow op={op} />}
      {step.action && (
        <PanelSectionRow>
          <div onFocusCapture={() => { recoveryFocused.current = true; }}
            onBlurCapture={(e) => { if (e.relatedTarget) recoveryFocused.current = false; }}>
            {step.action === "restart" ? (
              <ButtonItem layout="below" disabled={disabled || !!running} onClick={() => act("Restarting…", flows.restart)}>
                Restart Game Mode
              </ButtonItem>
            ) : step.action === "experimental" && r ? (
              <ButtonItem layout="below" disabled={gameDisabled} onClick={() => act("Changing Proton…", () => game.useExperimental(r.appid))}>
                Use Proton Experimental
              </ButtonItem>
            ) : r && (
              <Focusable flow-children="horizontal" style={{ display: "flex", gap: 8 }}>
                <div style={{ flex: 1 }}><ButtonItem layout="below" disabled={disabled}
                  onClick={() => act("Retrying…", () => game.retry(r.appid))}>Retry</ButtonItem></div>
                {r.pending_options?.kind === "on" && <div style={{ flex: 1 }}><ButtonItem layout="below" disabled={disabled}
                  onClick={() => act("Undoing…", () => game.undoPending(r))}>Undo</ButtonItem></div>}
              </Focusable>
            )}
          </div>
        </PanelSectionRow>
      )}
      {!advancedWork && !["global", "inject", "overlay"].includes(op.source ?? "") && <WorkRow op={op} />}
      <ResultRow status={status} />
    </PanelSection>
  );
}
