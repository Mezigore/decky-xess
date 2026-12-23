import {
  ButtonItem,
  ConfirmModal,
  DropdownItem,
  Field,
  PanelSection,
  PanelSectionRow,
  ToggleField,
  showModal,
  staticClasses,
} from "@decky/ui";
import { definePlugin, toaster } from "@decky/api";
import { ReactNode, useEffect, useMemo, useState } from "react";
import { FaMicrochip } from "react-icons/fa";

import * as backend from "./backend";
import type { Candidate, DllInfo, ExeChoice, GlobalStatus, Report } from "./backend";
import { Confirm, Flows, createFlows } from "./flows";
import { GlobalAdvanced } from "./global";
import { Act, createOperations } from "./ops";
import { createRequest } from "./request";
import * as steam from "./steam";

const RUNNING = -1;
const operations = createOperations();

const confirmChange: Confirm = (title, description, action) => new Promise((resolve) => {
  const cancel = () => resolve(false);
  showModal(
    <ConfirmModal
      strTitle={title}
      strDescription={<span style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{description}</span>}
      strOKButtonText={action}
      strCancelButtonText="Cancel"
      bDestructiveWarning
      onOK={() => resolve(true)}
      onCancel={cancel}
      onEscKeypress={cancel}
    />,
    undefined,
    { fnOnClose: () => setTimeout(cancel, 0) },
  );
});

function short(path: string | null | undefined, home?: string): string {
  if (!path) return "";
  return home && path.startsWith(home + "/") ? "~" + path.slice(home.length) : path;
}

function Row(props: { label: string; value?: ReactNode; desc?: ReactNode }) {
  return (
    <PanelSectionRow>
      <Field label={props.label} description={props.desc} focusable={true} highlightOnFocus={false}>
        {props.value}
      </Field>
    </PanelSectionRow>
  );
}

function dllLine(dlls: DllInfo[], family: string): string {
  const seen = new Map<string, number>();
  for (const d of dlls.filter((x) => x.family === family)) {
    const key = d.in_exe ? d.name : `${d.name} ${d.version ?? "(no version)"}`;
    seen.set(key, (seen.get(key) ?? 0) + 1);
  }
  if (seen.size === 0) return "none";
  return [...seen.entries()].map(([k, n]) => (n > 1 ? `${k} (${n} copies)` : k)).join(", ");
}

function DriverSection({ r }: { r: Report }) {
  const d = r.driver;
  const s = r.support;
  if (!d || !s) return null;
  const mesa = d.mesa ? `Mesa ${d.mesa.version}${d.mesa.git ? ` (git-${d.mesa.git})` : ""}` : "unknown";
  return (
    <PanelSection title="Driver">
      <Row label="Vulkan driver" value={mesa} desc={`${d.source}: ${short(d.icd?.json ?? d.icds[0], r.home)}`} />
      <Row
        label="GPU"
        value={r.gpu ? `${r.gpu.device}${r.gpu.generation ? ` (${r.gpu.generation})` : ""}` : "no Intel GPU"}
      />
      <Row
        label="XeSS on XMX"
        value={s.ok === true ? "supported" : s.ok === false ? "not available" : "unknown"}
        desc={[s.reason, s.note].filter(Boolean).join(". ")}
      />
      {d.session_layer && (
        <Row label="Session" desc="The whole session already loads VK_LAYER_XESS_xmx (xess-xmx-linux's install.sh)." />
      )}
    </PanelSection>
  );
}

function GameSection({ r }: { r: Report }) {
  const f = r.files;
  if (!f) return null;
  const p = r.proton;
  const ac = f.anticheat.map((a) => a.name).join(", ");
  const route =
    r.route === "plugin" ? "this plugin" : r.route === "manual" ? "by hand (xess-xmx-linux's wrapper)" : "none";
  return (
    <PanelSection title="Game">
      <Row
        label="Proton"
        value={p?.name ? `${p.name} ${p.version ?? ""}` : "not run yet"}
        desc={p?.configured ? `Steam setting: ${p.configured}` : undefined}
      />
      <Row label="XeSS" value={dllLine(f.dlls, "xess")} />
      <Row label="DLSS" value={dllLine(f.dlls, "dlss")} />
      <Row label="FSR" value={dllLine(f.dlls, "fsr")} />
      <Row
        label="Anti-cheat"
        value={ac || "none found"}
        desc={ac ? "No XeSS library swap (XESS=latest) in this game." : undefined}
      />
      {r.xess_latest && (
        <Row
          label="Newer XeSS"
          value={r.xess_latest.allowed ? "possible" : "no"}
          desc={r.xess_latest.reason}
        />
      )}
      {f.optiscaler.length > 0 && <Row label="OptiScaler" value="found" desc={f.optiscaler.join(", ")} />}
      <Row
        label="Launch options"
        value={route}
        desc={
          (r.launch_options || "(empty)") +
          (r.options_problems && r.options_problems.length ? ` (${r.options_problems.join("; ")})` : "")
        }
      />
    </PanelSection>
  );
}

function PackageSection({ r }: { r: Report }) {
  const k = r.package;
  if (!k) return null;
  const pf = r.proton_files;
  const xf = r.prefix_files;
  const pkgValue = k.present
    ? `${k.version ?? "unknown version"}${k.managed ? "" : " (not the plugin's)"}`
    : "not installed";
  const pkgDesc = k.present
    ? `${short(k.dir, r.home)}; compiler ${k.compiler ? "yes" : "no"}; XeSS SDK ${k.xess_sdk ?? "no"}` +
      (k.missing.length ? `; missing: ${k.missing.join(", ")}` : "")
    : `The plugin installs release ${k.pinned}.`;
  const hook = pf
    ? { ours: "the plugin's hook", other: `hook of ${short(pf.hook_package, r.home)}`, user: "your own user_settings.py", none: "no hook" }[pf.hook]
    : "";
  return (
    <PanelSection title="xess-xmx-linux">
      <Row label="Package" value={pkgValue} desc={pkgDesc} />
      {pf && (
        <Row
          label="Proton files"
          value={pf.igdext === "shim" ? "shim" : pf.igdext === "stock" ? "Proton's own" : "no igdext64.dll"}
          desc={`${pf.name}: ${hook}${pf.stock_backup ? "; original kept as .stock" : ""}`}
        />
      )}
      {xf && (
        <Row
          label="Prefix files"
          value={!xf.ready ? "prefix not ready" : xf.shim ? "shim" : "no shim"}
          desc={`ControlLib.dll: ${xf.controllib === "package" ? "the package's" : xf.controllib}`}
        />
      )}
    </PanelSection>
  );
}

function LastRunSection({ r }: { r: Report }) {
  const l = r.last_run;
  if (!l) return null;
  const opti = r.injection?.log?.lines ?? [];
  const extra = [l.hook_last ? `hook log: ${l.hook_last}` : "", ...l.journal, ...opti.map((x) => `OptiScaler: ${x}`)]
    .filter(Boolean)
    .join("\n");
  return (
    <PanelSection title="Last run">
      <Row
        label="Result"
        value={
          l.status === "xmx" || l.status === "xmx_other" ? (
            "XMX"
          ) : l.status === "never" ? (
            "no run yet"
          ) : (
            <span style={{ color: "#ff6b6b", fontWeight: "bold" }}>NO XMX</span>
          )
        }
        desc={l.text}
      />
      {extra && <Row label="Logs" desc={<span style={{ whiteSpace: "pre-wrap" }}>{extra}</span>} />}
    </PanelSection>
  );
}

const FG_OPTIONS = [
  { data: 0, label: "No override" },
  { data: 2, label: "2×" },
  { data: 3, label: "3×" },
  { data: 4, label: "4×" },
];

/** The four things a player needs: the status line and three switches. */
function MainSection(props: {
  r: Report | null;
  g: GlobalStatus | null;
  choice: number;
  running: string | null;
  flows: Flows;
  game: Flows;
  patcher: boolean;
  spoof: boolean;
  busy: string | null;
  disabled: boolean;
  status: string | null;
  act: Act;
}) {
  const { r, g, choice, running, flows, game, patcher, spoof, busy, disabled, status, act } = props;
  const sum = r?.found ? r.summary : null;
  const color = sum?.state === "active" || sum?.state === "ready" ? "#6bd66b"
    : sum?.state === "unverified" ? "#ffcb60" : sum?.state === "none" ? undefined : "#ff6b6b";
  const ac = r?.files?.anticheat ?? [];
  const injectOn = !!r?.settings?.inject;
  const overlayOn = !!r?.settings?.overlay;
  const injectWhy = !r?.found
    ? null
    : r.settings?.fg ? "Set frame generation to No override first."
    : ac.length ? `Not with anti-cheat (${ac.map((a) => a.name).join(", ")}).`
    : r.proton_hides_intel ? "This game's Proton hides the Intel GPU from XeSS: use Proton Experimental."
    : r.has_dlss_fsr ? null
    : r.has_xess ? "The game has XeSS of its own." : "The game has no DLSS or FSR.";

  return (
    <PanelSection>
      {sum && (
        <PanelSectionRow>
          <Field label={sum.text} description={sum.hint} focusable={true} highlightOnFocus={false}>
            <span style={{ color, fontSize: "20px" }}>●</span>
          </Field>
        </PanelSectionRow>
      )}
      {g && (
        <PanelSectionRow>
          <ToggleField
            label="XMX for every game"
            description={
              running ? `Close ${running} first` : g.check?.ok === false && g.config.enabled
                ? `Off in this session: ${g.check.reason}`
                : g.restart_needed
                  ? "Restart Game Mode to apply."
                  : undefined
            }
            checked={g.config.enabled}
            disabled={disabled || !!running}
            onChange={(on) => act(on ? "Switching on…" : "Switching off…", () => on ? flows.globalOn(g, choice) : flows.xmxOff())}
          />
        </PanelSectionRow>
      )}
      {g?.restart_needed && (
        <PanelSectionRow>
          <ButtonItem
            layout="below"
            disabled={disabled || !!running}
            description={running ? `Close ${running} to restart Game Mode` : undefined}
            onClick={() => act("Restarting…", flows.restart)}
          >
            Restart Game Mode
          </ButtonItem>
        </PanelSectionRow>
      )}
      {r?.pending_options && (
        <>
          <Row label="Launch options not confirmed" desc={r.pending_options.kind === "off"
            ? "Already switched off. Retry to finish removing the launch options."
            : "Retry the change or undo it by switching off this game's features."} />
          <PanelSectionRow>
            <ButtonItem layout="below" disabled={disabled} onClick={() => act("Retrying…", () => game.retry(r.appid))}>
              Retry
            </ButtonItem>
          </PanelSectionRow>
          <PanelSectionRow>
            <ButtonItem layout="below" disabled={disabled || r.pending_options.kind === "off"}
              onClick={() => act("Undoing…", () => game.undoPending(r))}>
              Undo
            </ButtonItem>
          </PanelSectionRow>
        </>
      )}
      {r?.found && (
        <PanelSectionRow>
          <ToggleField
            label="XeSS in place of DLSS/FSR"
            description={injectOn ? undefined : injectWhy ?? undefined}
            checked={injectOn}
            disabled={disabled || !!r.pending_options || (!injectOn && !!injectWhy)}
            onChange={(on) => act(on ? "Setting up XeSS…" : "Switching off…", () =>
              on ? game.injectOn(r, patcher, spoof) : game.injectOff(r.appid))}
          />
        </PanelSectionRow>
      )}
      {r?.found && r.proton_hides_intel && !injectOn && (
        <PanelSectionRow>
          <ButtonItem
            layout="below"
            disabled={disabled}
            description="This game's Proton hides the Intel GPU from XeSS. Restore the previous Proton in Advanced."
            onClick={() => act("Switching to Proton Experimental…", () => game.useExperimental(r.appid))}
          >
            Use Proton Experimental for this game
          </ButtonItem>
        </PanelSectionRow>
      )}
      {r?.found && (
        <PanelSectionRow>
          <ToggleField
            label="Upscaler overlay"
            description={overlayOn ? "A line in the bottom-right corner of this game." : undefined}
            checked={overlayOn}
            disabled={disabled || !!r.pending_options}
            onChange={(on) => act("Changing overlay…", () => game.overlay(r.appid, on))}
          />
        </PanelSectionRow>
      )}
      {(busy || status) && <Row label={busy ? "Working" : "Result"}
        desc={<span style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{busy ?? status}</span>} />}
    </PanelSection>
  );
}

/** Advanced, per game: where OptiScaler goes, XMX for one game, frame generation, newer XeSS. */
function AdvancedGame(props: {
  r: Report;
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
  const [latest, setLatest] = useState(!!r.settings?.xess_latest);
  const id = r.appid;
  const compat = r.compat;
  const globalOn = !!r.global?.config.enabled;
  const xmxOn = !!r.settings?.xmx;
  const injectOn = !!r.settings?.inject;
  const inj = r.injection;
  const selected = inj?.selected;
  const choice = (c: Candidate) => ({ exe_dir: c.dir, exe: c.exe, stamp: c.stamp });
  const edit = (c: Candidate, usePatcher: boolean, useSpoof?: boolean) =>
    act("Updating OptiScaler…", () => game.reconfigure(id, choice(c), usePatcher, useSpoof));
  const locked = disabled || !!r.running || !!r.pending_options;
  const pkg = r.package;
  const canXmx = r.support?.ok === true && !!pkg?.managed && !!pkg?.ready && r.route !== "manual";

  return (
    <PanelSection title="This game">
      {compat && (
        <PanelSectionRow>
          <ButtonItem layout="below" disabled={disabled}
            onClick={() => act("Checking Proton…", () => game.restoreProton(id, compat))}>
            Restore previous Proton ({compat.previous || "Steam's default"})
          </ButtonItem>
        </PanelSectionRow>
      )}
      {inj && inj.candidates.length > 0 && (
        <>
          <PanelSectionRow>
            <DropdownItem
              label="Game executable"
              description={inj.plan ? `OptiScaler: ${inj.plan.api.toUpperCase()}${inj.plan.fakenvapi ? ", fakenvapi" : ""}${
                inj.plan.api === "dx11" ? ", D3D11 bridge" : ""}${inj.plan.profile ? " (known game)" : ""}.` : "Choose the game's executable again."}
              rgOptions={inj.candidates.map((c, i) => ({ data: i, label: `${c.dir || "."}/${c.exe}` }))}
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
      {!globalOn && (
        <PanelSectionRow>
          <ToggleField
            label="XMX for this game only"
            description={
              xmxOn || canXmx
                ? "Through xess-xmx-linux's xmx-stock.sh in this game's launch options."
                : r.route === "manual"
                  ? "The launch options run xess-xmx-linux's own wrapper; take it out first."
                  : !pkg?.managed || !pkg?.ready
                    ? "Set up xess-xmx-linux first."
                    : r.support?.reason
            }
            checked={xmxOn}
            disabled={disabled || !!r.pending_options || (!xmxOn && !canXmx)}
            onChange={(on) => act(on ? "Switching on…" : "Switching off…", () =>
              on ? game.gameOn(r, latest) : game.xmxOff(id))}
          />
        </PanelSectionRow>
      )}
      <PanelSectionRow>
        <DropdownItem
          label="Frame generation"
          description={injectOn ? "Switch off XeSS in place of DLSS/FSR first."
            : `${r.fg?.text ?? ""}. At most 4×; the game's menu still switches it on and off.`}
          rgOptions={FG_OPTIONS}
          selectedOption={fg}
          disabled={disabled || !!r.pending_options || ((injectOn || !r.fg?.route) && fg === 0)}
          onChange={(o) => act("Saving…", () => game.frameGeneration(id, o.data as number))}
        />
      </PanelSectionRow>
      <PanelSectionRow>
        <ToggleField
          label="Newer XeSS (SDK 3.0.2) for the run"
          description={r.xess_latest?.reason}
          checked={latest}
          disabled={disabled || !!r.pending_options || (!latest && !r.xess_latest?.allowed)}
          onChange={(v) => {
            if (!xmxOn && !injectOn) setLatest(v);
            else act("Saving…", () => game.saveLatest(id, v));
          }}
        />
      </PanelSectionRow>
    </PanelSection>
  );
}

/** A new key hides the old answer immediately, before React runs the next effect. */
function useRefresh<T>(key: string, read: () => Promise<T>) {
  const [request] = useState(createRequest);
  const task = useMemo(() => ({ read }), [key]);
  const [result, setResult] = useState<{ task: typeof task; value?: T; error?: string }>();
  useEffect(() => {
    request.run(task.read, (value) => setResult({ task, value }), (error) => setResult({ task, error }));
    return request.cancel;
  }, [task, request]);
  return result?.task === task ? result : null;
}

function UninstalledSection(props: { act: Act; disabled: boolean; flows: Flows }) {
  const { act, disabled, flows } = props;
  const [whole, setWhole] = useState<Record<number, boolean>>({});
  const request = useRefresh("uninstalled", backend.listUninstalled);
  const list = request?.value;
  if (!Array.isArray(list)) {
    const error = request?.error ?? list?.error;
    return error ? <PanelSection title="Uninstalled games"><Row label="Error" desc={error} /></PanelSection> : null;
  }
  if (!list.length) return null;
  return (
    <PanelSection title="Uninstalled games">
      {list.map((u) => (
        <div key={u.appid}>
          <Row
            label={u.name}
            desc={`${u.plugin_files.length} plugin file(s) left in the game folder.`}
          />
          {u.folder && (
            <PanelSectionRow>
              <ToggleField
                label="Also remove the whole leftover folder"
                checked={!!whole[u.appid]}
                disabled={disabled}
                onChange={(v) => setWhole({ ...whole, [u.appid]: v })}
              />
            </PanelSectionRow>
          )}
          <PanelSectionRow>
            <ButtonItem
              layout="below"
              disabled={disabled}
              description="Removes the plugin's files and records and undoes its changes in Steam."
              onClick={() => act("Cleaning up…", () => flows.forget(u, !!whole[u.appid]))}
            >
              Forget and clean up
            </ButtonItem>
          </PanelSectionRow>
        </div>
      ))}
    </PanelSection>
  );
}

// kept outside the component: Decky mounts the panel again each time the Quick Access menu opens, and a
// dropdown's menu opens outside it
const remembered = { choice: RUNNING, advanced: false, appId: null as number | null };

function useOperations() {
  const [state, setState] = useState(operations.snapshot);
  useEffect(() => {
    const update = () => setState(operations.snapshot());
    const unsubscribe = operations.subscribe(update);
    update();
    return unsubscribe;
  }, []);
  return state;
}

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

function Content() {
  const { busy, status, revision } = useOperations();
  const { act } = operations;
  const running = useRunning();
  const [choice, setChoiceState] = useState<number>(remembered.choice);
  const setChoice = (c: number) => {
    if (operations.snapshot().busy) return;
    remembered.choice = c;
    setChoiceState(c);
  };
  const [advanced, setAdvancedState] = useState(remembered.advanced);
  const setAdvanced = (a: boolean) => {
    remembered.advanced = a;
    setAdvancedState(a);
  };
  const [driver, setDriver] = useState(0);
  const [exe, setExe] = useState<ExeChoice>();
  const [patcher, setPatcher] = useState<boolean>();
  const [spoof, setSpoof] = useState<boolean>();
  const [refresh, setRefresh] = useState(0);
  const key = `${revision}:${refresh}`;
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

  const library = useRefresh(String(refresh), backend.listGames);
  const games = Array.isArray(library?.value) ? library.value : [];
  const settings = useRefresh(key, backend.getPluginSettings);
  const disabled = !!busy || settings?.value?.read_only !== false;
  const global = useRefresh(key, backend.globalStatus);
  const g = global?.value && !global.value.error ? global.value : null;
  useEffect(() => {
    if (!g?.config.enabled) return;
    const selected = g.config.driver;
    const i = g.choices.findIndex((c) => c.kind === selected.kind && (c.kind === "system" || c.icd === selected.icd));
    setDriver(Math.max(i, 0));
  }, [g]);

  const preview = remembered.appId === appId ? exe : undefined;
  const current = useRefresh(`${key}:${appId}:${running}:${JSON.stringify(preview)}`, async () => {
    if (appId === null) return null;
    const [opts, tool] = await Promise.all([steam.readLaunchOptions(appId, 3000, true), steam.readCompatTool(appId)]);
    const r = await backend.gameReport(appId, opts ?? "", !!steam.runningTitle(appId), tool, preview);
    if (r.appid !== appId) throw new Error(r.error ?? "Steam returned a different game. Refresh and try again.");
    return { report: r, optionsUnread: opts === null };
  });
  const loading = appId !== null && !current;
  const report = current?.value?.report.appid === appId ? current.value.report : null;
  useEffect(() => {
    if (report?.settings?.inject) {
      setExe(undefined);
      setPatcher(undefined);
      setSpoof(undefined);
    }
  }, [report]);
  const error = current?.error ?? global?.error ?? global?.value?.error ?? settings?.error ?? settings?.value?.error
    ?? library?.error ?? (!Array.isArray(library?.value) && library?.value?.error);
  const drafts = {
    patcher: report?.settings?.inject ? report.settings.optipatcher : patcher ?? !!report?.injection?.optipatcher_listed,
    spoof: report?.settings?.inject ? report.settings.spoof : spoof ?? !!report?.injection?.plan?.spoof,
  };

  const runningTitle = (id?: number) => steam.runningTitle(id, games);
  const runningName = runningTitle();
  const flows = createFlows(backend, steam, confirmChange, runningTitle);
  const game = createFlows(backend, steam, confirmChange, runningTitle, () => {
    const selected = remembered.choice === RUNNING ? steam.runningAppId() : remembered.choice;
    if (!report?.found || report.appid !== appId || selected !== appId || revision !== operations.snapshot().revision) {
      throw new Error("The game changed. Check the selection and try again.");
    }
  });
  const options = [
    { data: RUNNING, label: running ? `Running: ${runningName ?? running}` : "Running game (none)" },
    ...games.map((x) => ({ data: x.appid, label: x.name })),
  ];

  return (
    <>
      <PanelSection>
        <PanelSectionRow>
          <DropdownItem
            label="Game"
            rgOptions={options}
            selectedOption={choice}
            disabled={!!busy}
            onChange={(o) => setChoice(o.data as number)}
          />
        </PanelSectionRow>
        {error && <Row label="Error" desc={error} />}
        {loading && <Row label={`Reading ${games.find((g) => g.appid === appId)?.name ?? appId}…`} />}
        {appId == null && <Row label="No game" desc="Start a game or pick one above." />}
        {report && !report.found && <Row label="Not found" desc={report.error} />}
      </PanelSection>
      <MainSection
        r={report}
        g={g}
        choice={driver}
        running={runningName}
        flows={flows}
        game={game}
        {...drafts}
        busy={busy}
        disabled={disabled}
        status={remembered.appId === appId ? status : null}
        act={act}
      />
      <UninstalledSection key={key} act={act} disabled={disabled} flows={flows} />
      <PanelSection>
        <PanelSectionRow>
          <ButtonItem layout="below" onClick={() => setAdvanced(!advanced)}>
            {advanced ? "Advanced ▾" : "Advanced ▸"}
          </ButtonItem>
        </PanelSectionRow>
      </PanelSection>
      {advanced && (
        <>
          {report && report.found && (
            <AdvancedGame
              r={report}
              game={game}
              {...drafts}
              setExe={(c) => { setExe(c); setSpoof(undefined); }}
              setPatcher={setPatcher}
              setSpoof={setSpoof}
              disabled={disabled}
              act={act}
            />
          )}
          {g && <GlobalAdvanced st={g} choice={driver} setChoice={setDriver} act={act} disabled={disabled} flows={flows} running={runningName} />}
          {report && report.found && (
            <>
              <DriverSection r={report} />
              <GameSection r={report} />
              <PackageSection r={report} />
              <LastRunSection r={report} />
            </>
          )}
          <PanelSection title="Plugin">
            {current?.value?.optionsUnread && <Row label="Launch options" desc="Steam did not answer: shown as empty." />}
            <PanelSectionRow>
              <ToggleField
                label="Read-only mode"
                description="Blocks changes from this panel. Existing settings still apply."
                checked={!!settings?.value?.read_only}
                disabled={!!busy || !settings?.value}
                onChange={(v) => act("Saving…", async () => {
                  const s = await backend.setReadOnly(v);
                  return s.error ?? (s.read_only ? "Read-only mode on." : "Read-only mode off.");
                })}
              />
            </PanelSectionRow>
            <PanelSectionRow>
              <ButtonItem layout="below" onClick={() => setRefresh((n) => n + 1)} disabled={loading || !!busy}>
                {loading ? "Reading…" : "Refresh"}
              </ButtonItem>
            </PanelSectionRow>
            <PanelSectionRow>
              <ButtonItem layout="below" disabled={disabled || !!runningName}
                description={runningName ? `Close ${runningName} first` : "Undo the plugin's changes before uninstalling it."}
                onClick={() => act("Removing…", flows.removeEverything)}>
                Remove everything
              </ButtonItem>
            </PanelSectionRow>
          </PanelSection>
        </>
      )}
    </>
  );
}

/** Show every failure, but only the first success after a change. */
function watchRuns() {
  const starts = new Map<number, number>();
  return steam.onAppLifetime(async (appId, isRunning) => {
    try {
      if (isRunning) {
        starts.set(appId, Date.now() / 1000);
        const opts = await steam.readLaunchOptions(appId);
        const c = await backend.launchCheck(appId, opts ?? "");
        if (c.expects && c.problems.length) {
          toaster.toast({ title: `No XMX for ${c.name ?? appId}`, body: c.problems.join("; "), critical: true, duration: 8000 });
        }
        return;
      }
      const since = starts.get(appId);
      starts.delete(appId);
      if (!since) return;
      const r = await backend.runResult(appId, since);
      if (!r.expects || r.error) return;
      if (r.status === "xmx") {
        if (!r.first_after_change) return;
        toaster.toast({
          title: "XeSS (XMX)",
          body: r.used
            ? `${r.name}: XeSS ran on XMX.`
            : `${r.name}: the XMX check passed; XeSS runs on XMX when the game uses it.`,
        });
      } else if (r.status === "not_used") {
        toaster.toast({ title: "XeSS (XMX)", body: `${r.name}: ${r.text}` });
      } else {
        toaster.toast({ title: `XeSS did not run on XMX: ${r.name}`, body: r.text ?? r.status, critical: true, duration: 10000 });
      }
    } catch (e) {
      console.error("decky-xess", e);
    }
  });
}

export default definePlugin(() => {
  const runs = watchRuns();
  return {
    name: "XeSS (XMX)",
    titleView: <div className={staticClasses.Title}>XeSS (XMX)</div>,
    content: <Content />,
    icon: <FaMicrochip />,
    onDismount() {
      runs.unregister();
    },
  };
});
