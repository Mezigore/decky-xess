import {
  ButtonItem, DialogBodyText, DialogButton, DialogHeader, Focusable, ModalRoot, Navigation,
  PanelSection, PanelSectionRow, ToggleField, showModal,
} from "@decky/ui";
import { useEffect, useRef, useState } from "react";

import * as backend from "../backend";
import type { ExeChoice, GlobalStatus, Report } from "../backend";
import { DETAILS, operations, readGame, readGlobal, remembered, RUNNING, useOperations, useRefresh } from "../controller";
import { PanelDropdown } from "../dropdown";
import { Confirm, createFlows } from "../flows";
import { nextStep, playerResult, Step } from "../panel";
import { ResultRow, WorkRow } from "../progress";
import * as steam from "../steam";
import { AdvancedGame } from "./game";
import { GlobalAdvanced } from "./global";
import { MainSection } from "./main";
import { UninstalledSection } from "./uninstalled";

const confirmChange: Confirm = (title, description, action) => new Promise((resolve) => {
  const finish = (accepted: boolean) => {
    resolve(accepted);
    modal.Close();
  };
  const cancel = () => finish(false);
  // Steam focuses the first button. ConfirmModal always puts the action there.
  const modal = showModal(
    <ModalRoot onCancel={cancel} onEscKeypress={cancel} bHideCloseIcon>
      <DialogHeader>{title}</DialogHeader>
      <DialogBodyText style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{description}</DialogBodyText>
      <Focusable flow-children="horizontal" style={{ display: "flex", gap: 16 }}>
        <DialogButton ref={(el) => el?.focus?.()} style={{ flex: 1 }} onClick={cancel}>Cancel</DialogButton>
        <DialogButton style={{ flex: 1 }} onClick={() => finish(true)}>{action}</DialogButton>
      </Focusable>
    </ModalRoot>,
    undefined,
    { fnOnClose: () => resolve(false) },
  );
});

function useRunning() {
  const [running, setRunning] = useState(steam.runningAppId);
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout>;
    const update = () => setRunning(steam.runningAppId());
    const reg = steam.onAppLifetime(() => {
      update();
      clearTimeout(timer);
      timer = setTimeout(update, 500); // Steam can update the router after the notification.
    });
    update();
    return () => {
      clearTimeout(timer);
      reg.unregister();
    };
  }, []);
  return running;
}

export function Content() {
  const op = useOperations();
  const { busy, status, revision } = op;
  const { act } = operations;
  const running = useRunning();
  const [choice, setChoiceState] = useState<number>(remembered.choice);
  const setChoice = (c: number) => {
    if (operations.snapshot().busy || remembered.choice === c) return;
    operations.clearStatus();
    remembered.choice = c;
    setChoiceState(c);
  };
  const [advanced, setAdvanced] = useState(remembered.advanced);
  const advancedButton = useRef<HTMLDivElement>(null);
  const previous = useRef<{ report: Report | null; global: GlobalStatus | null }>({ report: null, global: null });
  const [driver, setDriver] = useState(0);
  const [exe, setExe] = useState<ExeChoice>();
  const [patcher, setPatcher] = useState<boolean>();
  const [spoof, setSpoof] = useState<boolean>();
  const key = String(revision);
  const appId = choice === RUNNING ? running : choice;
  useEffect(() => {
    setExe(undefined);
    setPatcher(undefined);
    setSpoof(undefined);
    if (remembered.appId !== appId) {
      remembered.appId = appId;
      operations.clearStatus();
    }
  }, [appId]);

  const library = useRefresh("library", backend.listGames);
  const games = Array.isArray(library?.value) ? library.value : [];
  const settings = useRefresh(key, backend.getPluginSettings);
  const global = useRefresh(key, () => readGlobal(revision));
  const g = global?.value && !global.value.error ? global.value : null;
  useEffect(() => {
    if (!g?.config.enabled) return;
    const selected = g.config.driver;
    const i = g.choices.findIndex((c) => c.kind === selected.kind && (c.kind === "system" || c.icd === selected.icd));
    setDriver(Math.max(i, 0));
  }, [g]);

  const preview = remembered.appId === appId ? exe : undefined;
  const current = useRefresh(`${key}:${appId}:${running}:${JSON.stringify(preview)}`, async () =>
    appId === null ? null : readGame(appId, preview));
  const loading = appId !== null && !current;
  const disabled = !!busy || loading || settings?.value?.read_only !== false || !g;
  const report = current?.value?.report.appid === appId ? current.value.report : null;
  useEffect(() => {
    if (current) previous.current.report = report;
    if (global) previous.current.global = g;
    if (report?.settings?.inject) {
      setExe(undefined);
      setPatcher(undefined);
      setSpoof(undefined);
    }
  }, [report, current, g, global]);
  // Keep disabled controls mounted during a refresh of this same game, for the D-pad. Only the fresh
  // report above can authorize an action; switching games still clears the previous view immediately.
  const visible = loading && previous.current.report?.appid === appId ? previous.current.report : report;
  const session = global ? g : previous.current.global;
  const error = current?.error ?? global?.error ?? global?.value?.error ?? settings?.error ?? settings?.value?.error
    ?? library?.error ?? (!Array.isArray(library?.value) && library?.value?.error);
  const drafts = {
    patcher: visible?.settings?.inject ? visible.settings.optipatcher : patcher ?? !!visible?.injection?.optipatcher_listed,
    spoof: visible?.settings?.inject ? visible.settings.spoof : spoof ?? !!visible?.injection?.plan?.spoof,
  };

  const runningTitle = (id?: number) => steam.runningTitle(id, games);
  const runningName = runningTitle();
  const title = games.find((x) => x.appid === appId)?.name ?? runningTitle(appId ?? undefined) ?? appId;
  const step: Step = error ? { state: "failed", text: playerResult(`Could not read settings: ${error}`) }
    : loading || !g || !settings ? { text: `Reading ${title ?? "settings"}…`,
        action: session && visible ? nextStep(visible, session, runningName, false).action : undefined }
    : nextStep(report, g, runningName, !!settings.value?.read_only);
  const flows = createFlows(backend, steam, confirmChange, runningTitle);
  const game = createFlows(backend, steam, confirmChange, runningTitle, () => {
    const selected = remembered.choice === RUNNING ? steam.runningAppId() : remembered.choice;
    if (!report?.found || report.appid !== appId || selected !== appId || revision !== operations.snapshot().revision) {
      throw new Error("The game changed. Check the selection and try again.");
    }
  });
  const options = [
    { data: RUNNING, label: "Current game" },
    ...games.map((x) => ({ data: x.appid, label: x.name })),
  ];

  return (
    <>
      <PanelSection>
        <PanelSectionRow>
          <PanelDropdown
            label="Game"
            valueLabel={choice === RUNNING ? runningName ?? "No game running" : undefined}
            rgOptions={options}
            selectedOption={choice}
            disabled={!!busy}
            onChange={(o) => setChoice(o.data as number)}
          />
        </PanelSectionRow>
      </PanelSection>
      <MainSection
        r={visible}
        g={session}
        choice={driver}
        running={runningName}
        flows={flows}
        game={game}
        {...drafts}
        op={op}
        step={step}
        advanced={advanced}
        focusAdvanced={() => advancedButton.current?.querySelector<HTMLElement>("button, [tabindex]")?.focus()}
        disabled={disabled}
        status={remembered.appId === appId ? status : null}
        act={act}
      />
      <PanelSection>
        <PanelSectionRow>
          <div ref={advancedButton}>
            <ButtonItem layout="below" onClick={() => { remembered.advanced = !advanced; setAdvanced(!advanced); }}>
              {advanced ? "Advanced ▾" : "Advanced ▸"}
            </ButtonItem>
          </div>
        </PanelSectionRow>
      </PanelSection>
      {advanced && (
        <>
          {visible?.found && (
            <AdvancedGame
              r={visible}
              game={game}
              op={op}
              {...drafts}
              setExe={(c) => { operations.clearStatus(); setExe(c); setSpoof(undefined); }}
              setPatcher={setPatcher}
              setSpoof={setSpoof}
              disabled={disabled}
              act={act}
            />
          )}
          {session && <GlobalAdvanced st={session} op={op} choice={driver}
            setChoice={(i) => { operations.clearStatus(); setDriver(i); }} act={act} disabled={disabled} />}
          <UninstalledSection key={key} op={op} act={act} disabled={disabled} flows={flows} />
          <PanelSection title="Plugin">
            <PanelSectionRow>
              <ToggleField
                label="Read-only mode"
                description="Blocks changes from this panel. Existing settings still apply."
                checked={!!settings?.value?.read_only}
                disabled={!!busy || !settings?.value}
                onChange={(v) => act("Saving…", async () => {
                  const s = await backend.setReadOnly(v);
                  return s.error ?? (s.read_only ? "Read-only mode on." : "Read-only mode off.");
                }, "plugin")}
              />
            </PanelSectionRow>
            <PanelSectionRow>
              <ButtonItem layout="below" disabled={disabled || !!runningName}
                description={runningName ? `Close ${runningName} first` : "Undo the plugin's changes before uninstalling it."}
                onClick={() => act("Removing…", flows.removeEverything, "plugin")}>
                Remove everything
              </ButtonItem>
            </PanelSectionRow>
            <PanelSectionRow>
              <ButtonItem layout="below" disabled={!!busy || appId === null} onClick={() => {
                if (appId === null) return;
                remembered.details = appId;
                Navigation.Navigate(DETAILS);
                Navigation.CloseSideMenus();
              }}>Details</ButtonItem>
            </PanelSectionRow>
            {op.source === "plugin" && <><WorkRow op={op} /><ResultRow status={status} /></>}
          </PanelSection>
        </>
      )}
    </>
  );
}
