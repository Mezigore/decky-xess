import {
  ButtonItem,
  DialogBodyText,
  DialogButton,
  DialogHeader,
  Field,
  Focusable,
  ModalRoot,
  Navigation,
  PanelSection,
  PanelSectionRow,
  ToggleField,
  showModal,
  staticClasses,
} from "@decky/ui";
import { addEventListener, definePlugin, removeEventListener, routerHook, toaster } from "@decky/api";
import { ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { FaMicrochip } from "react-icons/fa";

import * as backend from "./backend";
import type { Candidate, DllInfo, ExeChoice, GlobalStatus, Report } from "./backend";
import { PanelDropdown } from "./dropdown";
import { Confirm, Flows, createFlows } from "./flows";
import { GlobalAdvanced } from "./global";
import { launchNotice, runNotice } from "./notices";
import { Act, Operation, createOperations } from "./ops";
import { injectionBlock, newerXeSS, nextStep, playerResult, Step, xmxBlock } from "./panel";
import { ResultRow, WorkRow } from "./progress";
import { createRequest } from "./request";
import * as steam from "./steam";

const RUNNING = -1;
const DETAILS = "/decky-xess/details";
const operations = createOperations();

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

function short(path: string | null | undefined, home?: string): string {
  if (!path) return "";
  return home && path.startsWith(home + "/") ? "~" + path.slice(home.length) : path;
}

function Info(props: { label: string; desc?: ReactNode }) {
  return (
    <PanelSectionRow>
      <Field label={props.label} description={props.desc} focusable={false} />
    </PanelSectionRow>
  );
}

/** Separate focus stops keep even a very long launch command or log readable with the D-pad. */
function Row({ label, value, desc }: { label: string; value?: ReactNode; desc?: string }) {
  const chunks = desc?.split("\n").flatMap((line) => line.match(/.{1,320}/gu) ?? []) ?? [];
  return (
    <>
      {(chunks.length ? chunks : [""]).map((text, i) => (
        <PanelSectionRow key={i}>
          <Field focusable highlightOnFocus label={i === 0 ? label : undefined} childrenLayout="below"
            description={text && <span style={{ whiteSpace: "pre-wrap", wordBreak: "break-all" }}>{text}</span>}>
            {i === 0 && value && <span style={{ wordBreak: "break-all" }}>{value}</span>}
          </Field>
        </PanelSectionRow>
      ))}
    </>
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
      <Row label="Session" value={d.session_layer ? "VK_LAYER_XESS_xmx loaded" : "Layer inactive"}
        desc={r.global?.check?.reason} />
    </PanelSection>
  );
}

function GameSection({ r, unread }: { r: Report; unread: boolean }) {
  const f = r.files;
  if (!f) return null;
  const p = r.proton;
  const ac = f.anticheat.map((a) => a.name).join(", ");
  const route =
    r.route === "plugin" ? "this plugin" : r.route === "manual" ? "by hand (xess-xmx-linux's wrapper)" : "none";
  return (
    <PanelSection title="Game files">
      <Row label="Install folder" desc={r.install_path} />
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
        value={unread ? "Steam did not answer" : route}
        desc={
          unread ? undefined : (r.launch_options || "(empty)") +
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
      {extra && <Row label="Logs" desc={extra} />}
    </PanelSection>
  );
}

async function readGame(appId: number, preview?: ExeChoice) {
  const [opts, tool] = await Promise.all([steam.readLaunchOptions(appId, 3000, true), steam.readCompatTool(appId)]);
  const report = await backend.gameReport(appId, opts ?? "", !!steam.runningTitle(appId), tool, preview);
  if (report.appid !== appId) throw new Error(report.error ?? "Steam returned a different game. Refresh and try again.");
  return { report, optionsUnread: opts === null };
}

function Details() {
  const [id] = useState(remembered.details);
  const { status } = useOperations();
  const [refresh, setRefresh] = useState(0);
  const result = useRefresh(`${id}:${refresh}`, () => readGame(id));
  const r = result?.value?.report;
  return (
    <Focusable flow-children="vertical" style={{ height: "100vh", boxSizing: "border-box", overflowY: "auto",
      padding: "48px 7% 64px", wordBreak: "break-all" }}>
      <PanelSection title={`XeSS details · ${r?.name ?? id}`}>
        <PanelSectionRow>
          <ButtonItem layout="below" disabled={!result} onClick={() => setRefresh((n) => n + 1)}>
            {result ? "Refresh" : "Reading…"}
          </ButtonItem>
        </PanelSectionRow>
        {(result?.error || r?.error) && <Row label="Error" desc={result?.error ?? r?.error} />}
        {status && <Row label="Last change" desc={status} />}
      </PanelSection>
      {r?.found && (
        <>
          <DriverSection r={r} />
          <GameSection r={r} unread={!!result?.value?.optionsUnread} />
          <PackageSection r={r} />
          <LastRunSection r={r} />
        </>
      )}
    </Focusable>
  );
}

const FG_OPTIONS = [
  { data: 0, label: "No override" },
  { data: 2, label: "2×" },
  { data: 3, label: "3×" },
  { data: 4, label: "4×" },
];

/** Keep all three controls mounted while reading the game. Recovery always follows them. */
function MainSection(props: {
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

/** Advanced, per game: where OptiScaler goes, XMX for one game, frame generation, newer XeSS. */
function AdvancedGame(props: {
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

function UninstalledSection(props: { act: Act; disabled: boolean; flows: Flows; op: Operation }) {
  const [open, setOpen] = useState(false);
  const [selected, select] = useState<number>();
  const request = useRefresh("uninstalled", backend.listUninstalled);
  const list = request?.value;
  const feedback = props.op.source === "cleanup" && <><WorkRow op={props.op} /><ResultRow status={props.op.status} /></>;
  if (!Array.isArray(list)) {
    const error = request?.error ?? list?.error;
    return error || feedback ? <PanelSection title="Uninstalled games">{error && <Info label="Error" desc={error} />}{feedback}</PanelSection> : null;
  }
  const u = list.find((item) => item.appid === selected) ?? list[0];
  if (!u) return feedback ? <PanelSection>{feedback}</PanelSection> : null;
  return (
    <PanelSection>
      <PanelSectionRow>
        <ButtonItem layout="below" onClick={() => setOpen(!open)}>
          Uninstalled games ({list.length}) {open ? "▾" : "▸"}
        </ButtonItem>
      </PanelSectionRow>
      {open && (
        <>
          <PanelSectionRow>
            <PanelDropdown label="Uninstalled game" selectedOption={u.appid} disabled={props.disabled}
              rgOptions={list.map((item) => ({ data: item.appid, label: item.name }))}
              onChange={(o) => { operations.clearStatus(); select(o.data as number); }} />
          </PanelSectionRow>
          <Leftover key={u.appid} u={u} {...props} />
        </>
      )}
      {feedback}
    </PanelSection>
  );
}

function Leftover({ u, act, disabled, flows }: { u: backend.UninstalledGame; act: Act; disabled: boolean; flows: Flows }) {
  const [whole, setWhole] = useState(false);
  const size = useRefresh(String(u.appid), async () => u.folder ? backend.leftoverSize(u.appid) : null);
  const known = size?.value?.folder === u.folder && !size?.value?.error;
  return (
    <>
      {u.folder && (
        <PanelSectionRow>
          <ToggleField label="Also remove the whole leftover folder" checked={whole} disabled={disabled || !known}
            description={known ? `${size?.value?.folder_size.toLocaleString()} bytes, including any personal files.`
              : size?.error ?? size?.value?.error ?? "Checking size…"} onChange={setWhole} />
        </PanelSectionRow>
      )}
      <PanelSectionRow>
        <ButtonItem layout="below" disabled={disabled}
          description={`Undo Steam changes and remove the plugin's records and ${u.plugin_files.length} leftover files.`}
          onClick={() => act("Cleaning up…", () => flows.forget(u, whole), "cleanup")}>
          Forget and clean up
        </ButtonItem>
      </PanelSectionRow>
    </>
  );
}

// kept outside the component: Decky mounts the panel again each time the Quick Access menu opens, and a
// dropdown's menu opens outside it
const remembered = { choice: RUNNING, details: 0, appId: null as number | null, advanced: false };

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
  const global = useRefresh(key, backend.globalStatus);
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

/** Show every failure, but only the first success after a change. */
function watchRuns() {
  const starts = new Map<number, number>();
  return steam.onAppLifetime(async (appId, isRunning) => {
    operations.clearStatus();
    try {
      if (isRunning) {
        starts.set(appId, Date.now() / 1000);
        const opts = await steam.readLaunchOptions(appId);
        const c = await backend.launchCheck(appId, opts ?? "");
        const notice = launchNotice(c);
        if (notice) toaster.toast(notice);
        return;
      }
      const since = starts.get(appId);
      starts.delete(appId);
      if (!since) return;
      const r = await backend.runResult(appId, since);
      const notice = runNotice(r);
      if (notice) toaster.toast(notice);
    } catch (e) {
      console.error("decky-xess", e);
    }
  });
}

export default definePlugin(() => {
  const runs = watchRuns();
  const progress = addEventListener("progress", operations.progress);
  routerHook.addRoute(DETAILS, Details, { exact: true });
  return {
    name: "XeSS (XMX)",
    titleView: <div className={staticClasses.Title}>XeSS (XMX)</div>,
    content: <Content />,
    icon: <FaMicrochip />,
    onDismount() {
      operations.clearStatus();
      routerHook.removeRoute(DETAILS);
      removeEventListener("progress", progress);
      runs.unregister();
    },
  };
});
