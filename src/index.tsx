import {
  ButtonItem,
  DropdownItem,
  Field,
  PanelSection,
  PanelSectionRow,
  ToggleField,
  staticClasses,
} from "@decky/ui";
import { definePlugin, toaster } from "@decky/api";
import { ReactNode, useCallback, useEffect, useState } from "react";
import { FaMicrochip } from "react-icons/fa";

import {
  DllInfo,
  EnableResult,
  GameEntry,
  GlobalStatus,
  Report,
  confirmOptions,
  disableGame,
  disableInject,
  enableGame,
  enableInject,
  gameReport,
  forgetCompatTool,
  forgetUninstalled,
  getPluginSettings,
  globalDisable,
  globalEnable,
  globalStatus,
  launchCheck,
  listGames,
  rememberCompatTool,
  restartGameMode,
  runResult,
  setFrameGeneration,
  setOverlay,
  setReadOnly,
  setupPackage,
  setupTools,
  uninstalledGames,
  updateGameSettings,
  Uninstalled,
} from "./backend";
import { GlobalAdvanced } from "./global";
import {
  onAppLifetime,
  readCompatTool,
  readLaunchOptions,
  runningAppId,
  writeCompatTool,
  writeLaunchOptions,
} from "./steam";

const RUNNING = -1;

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
  { data: 0, label: "Game's choice" },
  { data: 2, label: "2×" },
  { data: 3, label: "3×" },
  { data: 4, label: "4×" },
];

async function writeAndConfirm(id: number, res: { options: string; changed: boolean }, removing: boolean) {
  if (!res.changed && !removing) return null;
  const back = res.changed ? await writeLaunchOptions(id, res.options) : res.options;
  if (back === null) return "Steam did not answer";
  const c = await confirmOptions(id, back);
  if (c.error) return c.error;
  if (!c.ok) return `Steam has other launch options than the plugin wrote: ${back ?? "(no answer)"}`;
  return null;
}

type Act = (label: string, fn: () => Promise<string>) => Promise<void>;

/** The four things a player needs: the status line and three switches. */
function MainSection(props: {
  r: Report | null;
  g: GlobalStatus | null;
  choice: number;
  running: number | null;
  exeDir: number;
  patcher: boolean;
  spoof: boolean;
  busy: string | null;
  status: string | null;
  act: Act;
}) {
  const { r, g, choice, running, exeDir, patcher, spoof, busy, status, act } = props;
  const sum = r?.found ? r.summary : null;
  const color =
    sum?.state === "active" || sum?.state === "ready" ? "#6bd66b" : sum?.state === "none" ? undefined : "#ff6b6b";
  const ac = r?.files?.anticheat ?? [];
  const injectOn = !!r?.settings?.inject;
  const overlayOn = !!r?.settings?.overlay;
  const injectWhy = !r?.found
    ? null
    : ac.length
      ? `Not with anti-cheat (${ac.map((a) => a.name).join(", ")}).`
      : r.proton_hides_intel
        ? "This game's Proton hides the Intel GPU from XeSS: use Proton Experimental."
      : !r.has_dlss_fsr
        ? r.has_xess
          ? "The game has XeSS of its own."
          : "The game has no DLSS or FSR."
        : null;

  const switchGlobal = (on: boolean) =>
    act(on ? "Switching on…" : "Switching off…", async () => {
      if (!g) return "No status yet.";
      if (on && !g.package.ready) {
        const s = await setupPackage();
        if (s.error) return s.error;
      }
      const c = g.choices[choice] ?? g.choices[0];
      const res = on ? await globalEnable({ kind: c.kind, icd: c.icd }) : await globalDisable();
      return res.error ?? "Restart Game Mode to apply.";
    });

  const switchInject = (on: boolean) =>
    act(on ? "Putting OptiScaler in…" : "Taking OptiScaler out…", async () => {
      if (!r) return "No game.";
      const id = r.appid;
      if (on && !r.injection?.tools.optiscaler) {
        const t = await setupTools();
        if (t.error) return t.error;
      }
      const opts = await readLaunchOptions(id, 3000, true);
      if (opts === null) return "Steam did not give the launch options; nothing changed.";
      const tool = await readCompatTool(id);
      const res = on
        ? await enableInject(
            id,
            opts,
            { exe_dir: r.injection?.candidates[exeDir]?.dir, optipatcher: patcher, spoof, compat_tool: tool },
            id === running,
          )
        : await disableInject(id, opts, id === running);
      if (res.error) return res.error;
      const err = await writeAndConfirm(id, res, !on && res.changed);
      if (err) return err;
      if (!on && res.compat_restore !== undefined) {
        // the plugin set Proton Experimental for this game: the tool it had before comes back
        const back = await writeCompatTool(id, res.compat_restore);
        if (back !== res.compat_restore) return `Off, but Steam kept the tool "${back}" (wanted "${res.compat_restore}").`;
        await forgetCompatTool(id);
        return `Off; its compatibility tool is back to ${res.compat_restore || "Steam's default"}.`;
      }
      return on ? "On: choose DLSS (or FSR) in the game's menu; it runs as XeSS." : "Off.";
    });

  const useExperimental = () =>
    act("Switching to Proton Experimental…", async () => {
      if (!r) return "No game.";
      const id = r.appid;
      const prev = await readCompatTool(id);
      if (prev === null) return "Steam did not give the game's compatibility tool; nothing changed.";
      const rem = await rememberCompatTool(id, prev, "proton_experimental");
      if (rem.error) return rem.error;
      const back = await writeCompatTool(id, "proton_experimental");
      if (back !== "proton_experimental") return `Steam kept the tool "${back}".`;
      return "Proton Experimental set (Steam may prepare the game once at its next start). Now switch on XeSS in place of DLSS/FSR.";
    });

  const switchOverlay = (on: boolean) =>
    act(on ? "Switching the line on…" : "Switching the line off…", async () => {
      if (!r) return "No game.";
      const id = r.appid;
      const opts = await readLaunchOptions(id, 3000, true);
      if (opts === null) return "Steam did not give the launch options; nothing changed.";
      const res = await setOverlay(id, opts, on);
      if (res.error) return res.error;
      const err = await writeAndConfirm(id, res, !on && res.changed);
      if (err) return err;
      return on ? "From the game's next start (Shift+F12 hides it)." : "Off from the next start.";
    });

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
              g.check?.ok === false && g.config.enabled
                ? `Off in this session: ${g.check.reason}`
                : g.restart_needed
                  ? "Restart Game Mode to apply."
                  : undefined
            }
            checked={g.config.enabled}
            disabled={!!busy}
            onChange={switchGlobal}
          />
        </PanelSectionRow>
      )}
      {g?.restart_needed && (
        <PanelSectionRow>
          <ButtonItem
            layout="below"
            disabled={!!busy}
            onClick={() =>
              act("Restarting…", async () => {
                const x = await restartGameMode();
                return x.error ?? "Restarting Game Mode.";
              })
            }
          >
            Restart Game Mode
          </ButtonItem>
        </PanelSectionRow>
      )}
      {r?.found && (
        <PanelSectionRow>
          <ToggleField
            label="XeSS in place of DLSS/FSR"
            description={injectOn ? undefined : injectWhy ?? undefined}
            checked={injectOn}
            disabled={!!busy || (!injectOn && !!injectWhy)}
            onChange={switchInject}
          />
        </PanelSectionRow>
      )}
      {r?.found && r.proton_hides_intel && !injectOn && (
        <PanelSectionRow>
          <ButtonItem
            layout="below"
            disabled={!!busy}
            description="This game's Proton hides the Intel GPU from XeSS. The tool it has now comes back when XeSS in place of DLSS/FSR is switched off."
            onClick={useExperimental}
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
            disabled={!!busy}
            onChange={switchOverlay}
          />
        </PanelSectionRow>
      )}
      {(busy || status) && <Row label={busy ? "Working" : "Result"} desc={busy ?? status} />}
    </PanelSection>
  );
}

/** Advanced, per game: where OptiScaler goes, XMX for one game, frame generation, newer XeSS. */
function AdvancedGame(props: {
  r: Report;
  running: number | null;
  exeDir: number;
  setExeDir: (i: number) => void;
  patcher: boolean;
  setPatcher: (v: boolean) => void;
  spoof: boolean;
  setSpoof: (v: boolean) => void;
  busy: string | null;
  act: Act;
}) {
  const { r, running, exeDir, setExeDir, patcher, setPatcher, spoof, setSpoof, busy, act } = props;
  const [fg, setFg] = useState(r.settings?.fg ?? 0);
  const [latest, setLatest] = useState(!!r.settings?.xess_latest);
  useEffect(() => {
    setFg(r.settings?.fg ?? 0);
    setLatest(!!r.settings?.xess_latest);
  }, [r.appid, r.settings?.fg, r.settings?.xess_latest]);
  const id = r.appid;
  const globalOn = !!r.global?.config.enabled;
  const xmxOn = !!r.settings?.xmx && r.route === "plugin";
  const injectOn = !!r.settings?.inject;
  const inj = r.injection;
  const pkg = r.package;
  const canXmx = r.support?.ok === true && !!pkg?.managed && !!pkg?.ready && r.route !== "manual";

  const switchXmx = (on: boolean) =>
    act(on ? "Switching on…" : "Switching off…", async () => {
      const opts = await readLaunchOptions(id, 3000, true);
      if (opts === null) return "Steam did not give the launch options; nothing changed.";
      const res = on
        ? await enableGame(id, opts, { fg, xess_latest: latest }, id === running)
        : await disableGame(id, opts, id === running);
      if (res.error) return res.error;
      const err = await writeAndConfirm(id, res, !on && res.changed);
      if (err) return err;
      const notes = on && (res as EnableResult).notes?.length ? ` ${(res as EnableResult).notes.join(" ")}` : "";
      return (on ? `XMX for ${r.name} only: on from its next start.` : "Off.") + notes;
    });

  const switchFg = (n: number) =>
    act("Saving…", async () => {
      const opts = await readLaunchOptions(id, 3000, true);
      if (opts === null) return "Steam did not give the launch options; nothing changed.";
      const res = await setFrameGeneration(id, opts, n);
      if (res.error) return res.error;
      const err = await writeAndConfirm(id, res, n === 0 && res.changed);
      if (err) return err;
      setFg(n);
      const notes = res.notes?.length ? ` ${res.notes.join(" ")}` : "";
      return (n ? `${n}× from the next start.` : "The game's choice from the next start.") + notes;
    });

  const saveSettings = (next: { fg: number; xess_latest: boolean }) => {
    setFg(next.fg);
    setLatest(next.xess_latest);
    if (!xmxOn && !injectOn) return;
    act("Saving…", async () => {
      const res = await updateGameSettings(id, next, r.launch_options);
      return res.error ?? "Saved; the next start uses it.";
    });
  };

  return (
    <PanelSection title="This game">
      {!injectOn && inj && inj.candidates.length > 0 && (
        <>
          <PanelSectionRow>
            <DropdownItem
              label="OptiScaler's folder"
              description="Where the game's executable is: OptiScaler goes next to it."
              rgOptions={inj.candidates.map((c, i) => ({ data: i, label: `${c.dir || "."}/${c.exe}` }))}
              selectedOption={exeDir}
              disabled={!!busy}
              onChange={(o) => setExeDir(o.data as number)}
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
              disabled={!!busy}
              onChange={setPatcher}
            />
          </PanelSectionRow>
          <PanelSectionRow>
            <ToggleField
              label="GPU spoofing (Dxgi=true)"
              description={
                (inj.plan?.note ? inj.plan.note + ". " : "") +
                "Only for games that hide DLSS from Intel GPUs; foliage flicker was reported in Horizon Zero Dawn. Off by default."
              }
              checked={spoof}
              disabled={!!busy}
              onChange={setSpoof}
            />
          </PanelSectionRow>
        </>
      )}
      {inj?.plan && (
        <Row
          label="OptiScaler plan"
          desc={`${inj.plan.exe}: ${inj.plan.api.toUpperCase()}${inj.plan.fakenvapi ? ", fakenvapi" : ""}${
            inj.plan.api === "dx11" ? ", xess-xmx-linux's D3D11 bridge" : ""}${inj.plan.profile ? " (known game)" : ""}`}
        />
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
            disabled={!!busy || (!xmxOn && !canXmx)}
            onChange={switchXmx}
          />
        </PanelSectionRow>
      )}
      <PanelSectionRow>
        <DropdownItem
          label="Frame generation"
          description={`${r.fg?.text ?? ""}. At most 4×; the game's menu still switches it on and off.`}
          rgOptions={FG_OPTIONS}
          selectedOption={fg}
          disabled={!!busy || (!r.fg?.route && fg === 0)}
          onChange={(o) => switchFg(o.data as number)}
        />
      </PanelSectionRow>
      <PanelSectionRow>
        <ToggleField
          label="Newer XeSS (SDK 3.0.2) for the run"
          description={r.xess_latest?.reason}
          checked={latest}
          disabled={!!busy || (!latest && !r.xess_latest?.allowed)}
          onChange={(v) => saveSettings({ fg, xess_latest: v })}
        />
      </PanelSectionRow>
    </PanelSection>
  );
}

/** Games the plugin managed that Steam has uninstalled: forget them, clean their old folder, reset Steam's settings. */
function UninstalledSection(props: { act: Act; busy: string | null; tick: number }) {
  const { act, busy, tick } = props;
  const [list, setList] = useState<Uninstalled[]>([]);
  const [whole, setWhole] = useState<Record<number, boolean>>({});
  useEffect(() => {
    uninstalledGames().then((x) => setList(Array.isArray(x) ? x : []));
  }, [tick]);
  if (!list.length) return null;
  const mb = (n: number) => `${Math.round(n / 1048576)} MB`;
  return (
    <PanelSection title="Uninstalled games">
      {list.map((u) => (
        <div key={u.appid}>
          <Row
            label={u.name}
            desc={`${u.plugin_files.length} file(s) of the plugin in its old folder${u.folder ? `; Steam left ${mb(u.folder_size)} there` : ""}.`}
          />
          {u.folder && (
            <PanelSectionRow>
              <ToggleField
                label={`Also remove the whole leftover folder (${mb(u.folder_size)})`}
                checked={!!whole[u.appid]}
                disabled={!!busy}
                onChange={(v) => setWhole({ ...whole, [u.appid]: v })}
              />
            </PanelSectionRow>
          )}
          <PanelSectionRow>
            <ButtonItem
              layout="below"
              disabled={!!busy}
              description="Removes the plugin's files and records for this game, empties its launch options and sets Steam's default compatibility tool."
              onClick={() =>
                act("Cleaning up…", async () => {
                  const r = await forgetUninstalled(u.appid, !!whole[u.appid]);
                  if (r.error) return r.error;
                  const opts = await writeLaunchOptions(u.appid, r.options_reset ?? "");
                  const tool = await writeCompatTool(u.appid, r.compat_reset ?? "");
                  return `${u.name}: cleaned up (${(r.log ?? []).length} item(s)); launch options "${opts ?? "?"}", compatibility tool "${tool ?? "?"}".`;
                })
              }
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
const remembered = { choice: RUNNING, advanced: false };

function Content() {
  const [games, setGames] = useState<GameEntry[]>([]);
  const [choice, setChoiceState] = useState<number>(remembered.choice);
  const setChoice = (c: number) => {
    remembered.choice = c;
    setChoiceState(c);
  };
  const [running, setRunning] = useState<number | null>(runningAppId());
  const [report, setReport] = useState<Report | null>(null);
  const [loading, setLoading] = useState(false);
  const [optionsUnread, setOptionsUnread] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [readOnly, setReadOnlyState] = useState(false);
  const [advanced, setAdvancedState] = useState(remembered.advanced);
  const setAdvanced = (a: boolean) => {
    remembered.advanced = a;
    setAdvancedState(a);
  };
  const [g, setG] = useState<GlobalStatus | null>(null);
  const [driver, setDriver] = useState(0);
  const [exeDir, setExeDir] = useState(0);
  const [patcher, setPatcher] = useState(false);
  const [spoof, setSpoof] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [status, setStatus] = useState<string | null>(null);
  const [tick, setTick] = useState(0);

  const appId = choice === RUNNING ? running : choice;

  const loadGlobal = async () => {
    const s = await globalStatus();
    if (s.error) return;
    setG(s);
    const i = s.choices.findIndex(
      (c) => c.kind === s.config.driver.kind && (c.kind === "system" || c.icd === s.config.driver.icd),
    );
    if (s.config.enabled) setDriver(i >= 0 ? i : 0);
  };

  useEffect(() => {
    getPluginSettings().then((s) => setReadOnlyState(!!s.read_only));
    loadGlobal();
    listGames().then((x) => {
      if (Array.isArray(x)) setGames(x);
      else setError(x.error);
    });
    const reg = onAppLifetime(() => setTimeout(() => setRunning(runningAppId()), 500));
    return () => reg.unregister();
  }, []);

  const refresh = useCallback(async () => {
    setError(null);
    loadGlobal();
    if (appId == null) {
      setReport(null);
      return;
    }
    setLoading(true);
    try {
      const opts = await readLaunchOptions(appId);
      setOptionsUnread(opts === null);
      const tool = await readCompatTool(appId);
      const r = await gameReport(appId, opts ?? "", appId === running, tool);
      if (r.error) setError(r.error);
      setReport(r);
    } catch (e) {
      setError(String(e));
    } finally {
      setLoading(false);
    }
  }, [appId, running]);

  useEffect(() => {
    refresh();
  }, [refresh]);
  useEffect(() => {
    setExeDir(0);
    setPatcher(!!report?.injection?.optipatcher_listed);
    setSpoof(report?.settings?.inject ? !!report.settings.spoof : !!report?.injection?.plan?.spoof);
    setStatus(null);
  }, [report?.appid]);

  const act: Act = async (label, fn) => {
    setBusy(label);
    setStatus(null);
    try {
      setStatus(await fn());
    } catch (e) {
      setStatus(String(e));
    } finally {
      setBusy(null);
      setTick((t) => t + 1);
      refresh();
    }
  };

  const runningName = games.find((x) => x.appid === running)?.name;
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
            onChange={(o) => setChoice(o.data as number)}
          />
        </PanelSectionRow>
        {error && <Row label="Error" desc={error} />}
        {appId == null && <Row label="No game" desc="Start a game or pick one above." />}
        {report && !report.found && <Row label="Not found" desc={report.error} />}
      </PanelSection>
      <MainSection
        r={report}
        g={g}
        choice={driver}
        running={running}
        exeDir={exeDir}
        patcher={patcher}
        spoof={spoof}
        busy={busy}
        status={status}
        act={act}
      />
      <UninstalledSection act={act} busy={busy} tick={tick} />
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
              running={running}
              exeDir={exeDir}
              setExeDir={setExeDir}
              patcher={patcher}
              setPatcher={setPatcher}
              spoof={spoof}
              setSpoof={setSpoof}
              busy={busy}
              act={act}
            />
          )}
          {g && <GlobalAdvanced st={g} choice={driver} setChoice={setDriver} onChanged={refresh} />}
          {report && report.found && (
            <>
              <DriverSection r={report} />
              <GameSection r={report} />
              <PackageSection r={report} />
              <LastRunSection r={report} />
            </>
          )}
          <PanelSection title="Plugin">
            {optionsUnread && <Row label="Launch options" desc="Steam did not answer: shown as empty." />}
            <PanelSectionRow>
              <ToggleField
                label="Read-only mode"
                description="The plugin only reads: every switch is refused. Off by default."
                checked={readOnly}
                onChange={async (v) => {
                  const s = await setReadOnly(v);
                  setReadOnlyState(!!s.read_only);
                }}
              />
            </PanelSectionRow>
            <PanelSectionRow>
              <ButtonItem layout="below" onClick={() => refresh()} disabled={loading}>
                {loading ? "Reading…" : "Refresh"}
              </ButtonItem>
            </PanelSectionRow>
          </PanelSection>
        </>
      )}
    </>
  );
}

/** After each run: whether the XMX check passed; at each start: what keeps XeSS from XMX. Never silent. */
function watchRuns() {
  const starts = new Map<number, number>();
  return onAppLifetime(async (appId, isRunning) => {
    try {
      if (isRunning) {
        starts.set(appId, Date.now() / 1000);
        const opts = await readLaunchOptions(appId);
        const c = await launchCheck(appId, opts ?? "");
        if (c.expects && c.problems.length) {
          toaster.toast({ title: `No XMX for ${c.name ?? appId}`, body: c.problems.join("; "), critical: true, duration: 8000 });
        }
        return;
      }
      const since = starts.get(appId);
      starts.delete(appId);
      if (!since) return;
      const r = await runResult(appId, since);
      if (!r.expects || r.error) return;
      if (r.status === "xmx") {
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
