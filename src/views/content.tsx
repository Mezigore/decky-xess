import {
  DialogBodyText, DialogButton, DialogHeader, Focusable, ModalRoot, Navigation, showModal,
} from "@decky/ui";
import { useEffect, useRef, useState } from "react";

import * as backend from "../backend";
import type { GlobalStatus, Report } from "../backend";
import { DETAILS, Draft, operations, readGame, readGlobal, remembered, useOperations, useRefresh } from "../controller";
import { Page, Strip, Tab } from "../controls";
import { Confirm, createFlows } from "../flows";
import { nextStep, playerResult, Step } from "../panel";
import * as steam from "../steam";
import { css, steamCss } from "../style";
import { currentGame, followRunning, useSubject } from "../subject";
import { Diagnostics } from "./details";
import { GameSettings } from "./game";
import { Games } from "./games";
import { PluginControls, SessionDriver } from "./global";
import { MainSection } from "./main";

let initialTab: Tab = "Games";
function openPage(tab: Tab) {
  initialTab = tab;
  Navigation.Navigate(DETAILS);
  Navigation.CloseSideMenus();
}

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
  const [tab, setTab] = useState(initialTab);
  const browsing = page && tab === "Games";
  const diagnostics = page && tab === "Diagnostics";
  const [refresh, setRefresh] = useState(0);
  const key = `${revision}:${refresh}`;
  const library = useRefresh(`library:${refresh}:${browsing}`, async () => browsing ? null : backend.listGames());
  const overview = useRefresh(`overview:${key}:${browsing}`, async () => browsing ? backend.gamesOverview() : null);
  const libraryRequest = browsing ? overview : library;
  const list = libraryRequest?.value;
  const games = Array.isArray(list) ? list : [];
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
  const preview = diagnostics ? { ...exe, details: true as const } : exe;
  // useSubject checks Steam history in an effect once both reads finish. Start a
  // fresh request even for "none" so we don't paint first-run before that effect.
  const subjectReady = ready && !!libraryRequest;
  const subjectKey = appId ?? (subjectReady ? "none" : "waiting");
  const current = useRefresh(`${key}:${browsing}:${subjectKey}:${runningId}:${JSON.stringify(preview)}`, async () =>
    browsing || appId === null ? null : readGame(appId, preview));
  const loading = !subjectReady || !current;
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
    ?? library?.error ?? overview?.error ?? (!Array.isArray(list) && list?.error);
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
  const style = <style>{css + steamCss()}</style>;
  if (!page) return <div className="xs xs-panel">
    {style}
    <MainSection r={subjectReady ? visible : null} g={session} choice={choice} running={runningName} name={title} badge={badge}
      readOnly={!!settings?.value?.read_only} flows={flows} game={game} {...drafts} op={op} step={step}
      disabled={disabled} act={act} open={openPage} />
  </div>;

  const unread = !!current?.value?.optionsUnread;
  const problem = error || visible?.error;
  const notes = <>
    {problem && <div className="xs-notice" role="alert">{diagnostics ? problem : playerResult(problem)}</div>}
    {settings?.value?.read_only && <div className="xs-notice">Read-only mode is on in Diagnostics.</div>}
    <Strip op={op} />
  </>;
  let body;
  if (browsing) {
    body = Array.isArray(overview?.value) ? <Games games={overview.value} appId={appId} runningId={runningId}
      disabled={!!busy} select={(id) => { if (choose(id)) setTab("Game settings"); }} />
      : !problem && <div className="xs-muted">Reading library…</div>;
  } else if (diagnostics) {
    body = <Diagnostics r={visible} unread={unread} loading={loading || !!busy}
      status={status && status !== playerResult(status) ? status : null} refresh={() => setRefresh((n) => n + 1)}>
      {session && <SessionDriver st={session} choice={choice} act={act} disabled={disabled}
        setChoice={(i) => { operations.clearStatus(); remembered.driver = session.choices[i]; setDriver(remembered.driver); }} />}
      <PluginControls refreshKey={key} settings={settings?.value} busy={!!busy} disabled={disabled}
        running={runningName} act={act} flows={flows} />
    </Diagnostics>;
  } else {
    body = visible?.found ? <GameSettings r={visible} game={game} {...drafts} disabled={disabled} act={act}
      unread={unread} setExe={(c) => edit({ exe: c, spoof: undefined })}
      setPatcher={(patcher) => edit({ patcher })} setSpoof={(spoof) => edit({ spoof })} />
      : <div className="xs-muted">{loading ? "Reading game settings…" : "Select a game on the Games tab."}</div>;
  }
  return <div className="xs xs-full">
    {style}
    <Page name={title} tab={tab} select={setTab} notes={notes}>{body}</Page>
  </div>;
}
