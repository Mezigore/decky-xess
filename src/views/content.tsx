import {
  DialogBodyText, DialogButton, DialogHeader, Focusable, ModalRoot, Navigation, showModal,
} from "@decky/ui";
import { useEffect, useRef, useState } from "react";

import * as backend from "../backend";
import type { GlobalStatus } from "../backend";
import { DETAILS, Draft, operations, readGame, readGlobal, remembered, useOperations, useRefresh } from "../controller";
import { Button, Page, Strip, Tab } from "../controls";
import { Confirm, createFlows } from "../flows";
import { Game, playerResult } from "../panel";
import * as steam from "../steam";
import { css, steamCss } from "../style";
import { currentGame, followRunning, useSubject } from "../subject";
import { Diagnostics } from "./details";
import { GameSettings } from "./game";
import { Games } from "./games";
import { createActions } from "./actions";
import { Installed } from "./installed";
import { Destination, MainSection, Open } from "./main";

let initial: { tab: Tab; destination?: Destination } = { tab: "Games" };
function openPage(tab: Tab, destination?: Destination) {
  initial = { tab, destination };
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
      <DialogBodyText style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere", maxHeight: "45vh", overflowY: "auto" }}>{description}</DialogBodyText>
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
  const [{ tab, destination }, navigate] = useState(initial);
  const open: Open = (tab, destination) => navigate({ tab, destination });
  const browsing = page && tab === "Games";
  const diagnostics = page && tab === "Diagnostics";
  const [refresh, setRefresh] = useState(0);
  const key = `${revision}:${refresh}`;
  const library = useRefresh(`library:${refresh}:${browsing}`, async () => browsing ? null : backend.listGames());
  const overview = useRefresh(`overview:${key}:${browsing}`, async () => browsing ? backend.gamesOverviewTiles() : null);
  const libraryRequest = browsing ? overview : library;
  const list = libraryRequest?.value;
  const games = Array.isArray(list) ? list : [];
  const { appId, badge, name, runningId, runningName, ready, choose } = useSubject(games);
  const previous = useRef<{ report: Game | null; global: GlobalStatus | null }>({ report: null, global: null });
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
  const initialRevision = useRef(revision);
  const preview = diagnostics || refresh || revision !== initialRevision.current ? { ...exe, details: true as const } : exe;
  // useSubject checks Steam history in an effect once both reads finish. Start a
  // fresh request even for "none" so we don't paint first-run before that effect.
  const subjectReady = ready && !!libraryRequest;
  const subjectKey = appId ?? (subjectReady ? "none" : "waiting");
  const current = useRefresh(`${key}:${browsing}:${subjectKey}:${runningId}:${JSON.stringify(preview)}`, async () =>
    browsing || appId === null ? null : readGame(appId, preview));
  const loading = !subjectReady || !current;
  const disabled = !!busy || loading || settings?.value?.read_only !== false || !!settings.value.error || !g;
  const received = current?.value?.reply;
  const report = received?.found && received.appid === appId ? received : null;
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
  const shown = loading && previous.current.report?.appid === appId ? previous.current.report : report;
  const checking = shown && op.checking?.includes(shown.appid);
  const visible: Game | null = checking ? { ...shown, running: false, running_since: null,
    checklist: shown.checklist.map(row => row.id === "run" ? { ...row, state: "pending", text: "Checking the run…", detail: null, action: null } : row),
    card: { ...shown.card, primary: "run", compact: "Checking the run…", state: "pending" } } : shown;
  const session = global ? g : previous.current.global;
  const problem = current?.error ?? global?.error ?? global?.value?.error ?? settings?.error ?? settings?.value?.error
    ?? library?.error ?? overview?.error ?? (!Array.isArray(list) ? list?.error : received?.error);
  const drafts = {
    patcher: visible?.settings?.inject ? visible.settings.optipatcher : patcher ?? !!visible?.injection?.optipatcher_listed,
    spoof: visible?.settings?.inject ? visible.settings.spoof : spoof ?? !!visible?.injection?.plan?.spoof,
  };

  const runningTitle = (id?: number) => steam.runningTitle(id, games);
  const title = visible?.name ?? name ?? (appId === null ? null : `Game ${appId}`);
  const retry = () => setRefresh(n => n + 1);
  const flows = createFlows(backend, steam, confirmChange, runningTitle);
  const guard = () => {
    followRunning();
    if (!report?.found || report.appid !== appId || currentGame() !== appId || revision !== operations.snapshot().revision) {
      throw new Error("The game changed. Check the selection and try again.");
    }
  };
  const game = createFlows(backend, steam, confirmChange, runningTitle, guard);
  const removeChanges = (id: number, name: string, preview: string) => {
    const confirm: Confirm = (title, description, action) => confirmChange(title, `${description}\n\n${preview}`, action);
    return createFlows(backend, steam, confirm, runningTitle, guard).removeGameChanges(id, name);
  };
  const actions = createActions(confirmChange, game, flows, guard, revision);
  const sharedLocked = disabled || !!runningName;
  const controls = { actions, ...drafts, disabled: disabled || !report || report.launch_options === null, sharedLocked };
  const lock = settings?.value?.read_only ? "Read-only mode is on in Diagnostics." : runningName ?
    `Close ${runningName} to ${runningId === appId ? "make changes" : "change shared settings"}.` : null;
  const messages = <>
    {problem && <div className="xs-notice xs-line" role="alert">
      {problem === "library offline" ? "Reconnect the drive to check this game." : diagnostics ? problem : playerResult(problem)}
      <Button className="xs-short" disabled={!!busy} action={retry}>Retry</Button>
    </div>}
    {lock && !browsing && !diagnostics && <div className="xs-notice">{lock}</div>}
  </>;
  const style = <style>{css + steamCss()}</style>;
  if (!page) return <div className="xs xs-panel">
    {style}
    <MainSection r={subjectReady ? visible : null} g={session} name={title} badge={badge}
      {...controls} op={op} notes={messages} loading={loading} open={openPage} />
  </div>;

  const rawStatus = diagnostics && status && status !== playerResult(status) ? status : null;
  const notes = <>{messages}{!rawStatus && <Strip op={op} />}</>;
  let body;
  if (browsing) {
    body = Array.isArray(overview?.value) ? <Games games={overview.value} appId={appId} runningId={runningId}
      checking={op.checking} disabled={!!busy} select={(id) => { if (choose(id)) open("Game settings"); }} />
      : !problem && <div className="xs-muted">Reading library…</div>;
  } else if (diagnostics) {
    body = <Diagnostics r={visible} loading={loading || !!busy} settings={settings?.value}
      status={rawStatus} refresh={retry} />;
  } else if (tab === "Installed") {
    body = <Installed key={appId} r={visible} g={session} appId={appId} name={title} destination={destination}
      actions={actions} sharedLocked={sharedLocked} disabled={disabled || !report} refreshKey={key} refresh={retry} busy={!!busy}
      removeChanges={removeChanges} />;
  } else {
    body = visible && session ? <GameSettings key={appId} r={visible} g={session} {...controls} open={open}
      refresh={retry} loading={loading || !!busy || !g || !settings} setExe={(c) => edit({ exe: c, spoof: undefined })}
      setPatcher={(patcher) => edit({ patcher })} setSpoof={(spoof) => edit({ spoof })} />
      : <div className="xs-stack">{loading ? "Reading game settings…" : !problem && "Choose a game to check XeSS."}
        <Button action={() => open("Games")}>Choose game</Button></div>;
  }
  return <div className="xs xs-full">
    {style}
    <Page name={title} tab={tab} select={open} notes={notes}>{body}</Page>
  </div>;
}
