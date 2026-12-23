import {
  DialogBodyText, DialogButton, DialogHeader, Focusable, ModalRoot,
  PanelSection, PanelSectionRow, ToggleField, showModal,
} from "@decky/ui";
import { useEffect, useRef, useState } from "react";

import * as backend from "../backend";
import type { GlobalStatus, Report } from "../backend";
import { Draft, operations, readGame, readGlobal, remembered, useOperations, useRefresh } from "../controller";
import { Button } from "../controls";
import { Confirm, createFlows } from "../flows";
import { nextStep, playerResult, Step } from "../panel";
import { ResultRow, WorkRow } from "../progress";
import * as steam from "../steam";
import { css, steamCss } from "../style";
import { currentGame, followRunning, useSubject } from "../subject";
import { Details, openDetails } from "./details";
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

export function Content({ page = false }: { page?: boolean }) {
  const op = useOperations();
  const { busy, status, revision } = op;
  const { act } = operations;
  const [refresh, setRefresh] = useState(0);
  const key = `${revision}:${refresh}`;
  const library = useRefresh(`library:${refresh}`, backend.listGames);
  const games = Array.isArray(library?.value) ? library.value : [];
  const { appId, badge, name, runningId, runningName, ready, choose } = useSubject(games);
  const previous = useRef<{ report: Report | null; global: GlobalStatus | null }>({ report: null, global: null });
  const [driver, setDriver] = useState(remembered.driver);
  const [draft, setDraft] = useState(remembered.draft);
  const { exe, patcher, spoof } = draft.id === appId ? draft : {};
  const edit = (change: Partial<Draft>) => {
    operations.clearStatus();
    remembered.draft = { id: appId, exe, patcher, spoof, ...change };
    setDraft(remembered.draft);
  };
  const settings = useRefresh(key, backend.getPluginSettings);
  const global = useRefresh(key, () => readGlobal(revision));
  const g = global?.value && !global.value.error ? global.value : null;
  const preview = page ? { ...exe, details: true as const } : exe;
  const current = useRefresh(`${key}:${appId}:${runningId}:${JSON.stringify(preview)}`, async () =>
    appId === null ? null : readGame(appId, preview));
  const loading = appId === null ? !ready : !current;
  const disabled = !!busy || loading || settings?.value?.read_only !== false || !g;
  const received = current?.value?.report;
  const report = received && received.appid === appId ? received : null;
  useEffect(() => {
    if (current) previous.current.report = report;
    if (global) previous.current.global = g;
    if (appId !== null && (draft.id !== appId || (report?.settings?.inject && (exe || patcher != null || spoof != null)))) {
      remembered.draft = { id: appId };
      setDraft(remembered.draft);
    }
  }, [appId, report, current, g, global]);
  // Keep disabled controls mounted during a refresh of this same game, for the D-pad. Only the fresh
  // report above can authorize an action; switching games still clears the previous view immediately.
  const visible = loading && previous.current.report?.appid === appId ? previous.current.report : report;
  const session = global ? g : previous.current.global;
  const selected = session?.config.enabled ? session.config.driver : driver;
  const choice = Math.max(0, session?.choices.findIndex((c) =>
    c.kind === selected?.kind && (c.kind === "system" || c.icd === selected.icd)) ?? -1);
  const error = current?.error ?? global?.error ?? global?.value?.error ?? settings?.error ?? settings?.value?.error
    ?? library?.error ?? (!Array.isArray(library?.value) && library?.value?.error);
  const drafts = {
    patcher: visible?.settings?.inject ? visible.settings.optipatcher : patcher ?? !!visible?.injection?.optipatcher_listed,
    spoof: visible?.settings?.inject ? visible.settings.spoof : spoof ?? !!visible?.injection?.plan?.spoof,
  };

  const runningTitle = (id?: number) => steam.runningTitle(id, games);
  const title = visible?.name ?? name ?? (appId === null ? null : `Game ${appId}`);
  const step: Step = error ? { state: "failed", text: playerResult(`Could not read settings: ${error}`) }
    : loading || !g || !settings ? { text: "Reading settings…", reading: true,
        action: session && visible ? nextStep(visible, session, runningName, false).action : undefined }
    : nextStep(report, g, runningName, !!settings.value?.read_only);
  const flows = createFlows(backend, steam, confirmChange, runningTitle);
  const game = createFlows(backend, steam, confirmChange, runningTitle, () => {
    followRunning();
    if (!report?.found || report.appid !== appId || currentGame() !== appId || revision !== operations.snapshot().revision) {
      throw new Error("The game changed. Check the selection and try again.");
    }
  });
  return <div className={page ? "xs xs-full" : "xs xs-panel"}>
    <style>{css + steamCss()}</style>
    {!page ? <MainSection r={visible} g={session} choice={choice} running={runningName} name={title} badge={badge}
      readOnly={!!settings?.value?.read_only} flows={flows} game={game} {...drafts} op={op} step={step}
      disabled={disabled} act={act} open={openDetails} /> :
      <Details r={visible} id={appId} games={games} choose={choose} unread={!!current?.value?.optionsUnread}
        loading={loading || !library} error={error || undefined} refresh={() => setRefresh((n) => n + 1)}>
          {visible?.found && (
            <AdvancedGame
              r={visible}
              game={game}
              op={op}
              {...drafts}
              setExe={(c) => edit({ exe: c, spoof: undefined })}
              setPatcher={(patcher) => edit({ patcher })}
              setSpoof={(spoof) => edit({ spoof })}
              disabled={disabled}
              act={act}
            />
          )}
          {session && <GlobalAdvanced st={session} op={op} choice={choice}
            setChoice={(i) => { operations.clearStatus(); remembered.driver = session.choices[i]; setDriver(remembered.driver); }}
            act={act} disabled={disabled} />}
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
              <div className="xs-stack">
                <div className="xs-muted">{runningName ? `Close ${runningName} first` : "Undo the plugin's changes before uninstalling it."}</div>
                <Button className="xs-danger" disabled={disabled || !!runningName}
                  action={() => act("Removing…", flows.removeEverything, "plugin")}>Remove everything</Button>
              </div>
            </PanelSectionRow>
            {op.source === "plugin" && <><WorkRow op={op} /><ResultRow status={status} /></>}
          </PanelSection>
      </Details>}
  </div>;
}
