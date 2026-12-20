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
  Report,
  confirmOptions,
  disableGame,
  disableInject,
  enableGame,
  enableInject,
  gameReport,
  getPluginSettings,
  launchCheck,
  listGames,
  runResult,
  setDevWrites,
  updateGameSettings,
} from "./backend";
import { GlobalSection } from "./global";
import { onAppLifetime, readLaunchOptions, runningAppId, writeLaunchOptions } from "./steam";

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
    const key = `${d.name} ${d.version ?? "(no version)"}`;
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
  const c = await confirmOptions(id, back ?? "");
  if (c.error) return c.error;
  if (!c.ok) return `Steam has other launch options than the plugin wrote: ${back ?? "(no answer)"}`;
  return null;
}

/** Per game: OptiScaler in place of DLSS/FSR, XMX through the wrapper when the global mode is off, settings. */
function ChangesSection(props: { r: Report | null; running: number | null; dev: boolean; onChanged: () => void }) {
  const { r, running, dev, onChanged } = props;
  const [busy, setBusy] = useState<string | null>(null);
  const [status, setStatus] = useState<string | null>(null);
  const [fg, setFg] = useState(0);
  const [latest, setLatest] = useState(false);
  const [exeDir, setExeDir] = useState(0);
  const [patcher, setPatcher] = useState(false);

  useEffect(() => {
    setFg(r?.settings?.fg ?? 0);
    setLatest(!!r?.settings?.xess_latest);
    setPatcher(r?.settings?.inject ? !!r.settings.optipatcher : !!r?.injection?.optipatcher_listed);
    setExeDir(0);
    setStatus(null);
  }, [r?.appid, r?.settings?.fg, r?.settings?.xess_latest, r?.settings?.inject]);

  if (!dev || !r?.found) return null;

  const act = async (label: string, fn: () => Promise<string>) => {
    setBusy(label);
    setStatus(null);
    try {
      setStatus(await fn());
    } catch (e) {
      setStatus(String(e));
    } finally {
      setBusy(null);
      onChanged();
    }
  };

  const id = r.appid;
  const globalOn = !!r.global?.config.enabled;
  const xmxOn = !!r.settings?.xmx && r.route === "plugin";
  const injectOn = !!r.settings?.inject;
  const inj = r.injection;
  const ac = r.files?.anticheat ?? [];
  const pkg = r.package;
  const canXmx = r.support?.ok === true && !!pkg?.managed && !!pkg?.ready && r.route !== "manual";
  const injectBlock = ac.length
    ? `Anti-cheat found (${ac.map((a) => a.name).join(", ")}): no injection.`
    : !inj?.tools.optiscaler
      ? "Set up OptiScaler above first."
      : !globalOn && !xmxOn
        ? "Switch on XMX for every game (or XMX for this game) first: without XMX XeSS would run on DP4a."
        : r.support?.ok !== true
          ? r.support?.reason
          : null;

  const switchInject = (on: boolean) =>
    act(on ? "Putting OptiScaler in…" : "Taking OptiScaler out…", async () => {
      const opts = await readLaunchOptions(id, 3000, true);
      if (opts === null) return "Steam did not give the launch options; nothing changed.";
      const res = on
        ? await enableInject(id, opts, { exe_dir: inj?.candidates[exeDir]?.dir, optipatcher: patcher }, id === running)
        : await disableInject(id, opts, id === running);
      if (res.error) return res.error;
      const err = await writeAndConfirm(id, res, !on && res.changed);
      if (err) return err;
      return (on ? "OptiScaler is in: choose DLSS (or FSR) in the game's menu; it runs as XeSS on XMX. " : "OptiScaler is out. ") +
        (res.notes ?? []).join(" ");
    });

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
      return (on ? `XeSS on XMX is on for ${r.name} from its next start.` : `XeSS on XMX is off for ${r.name}.`) + notes;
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
      <PanelSectionRow>
        <ToggleField
          label="XeSS in place of DLSS or FSR"
          description={
            injectOn
              ? `OptiScaler in ${short(inj?.dir ?? r.settings?.inject_dir, r.home)}${r.settings?.optipatcher ? " with OptiPatcher" : ""}.`
              : injectBlock ?? "OptiScaler as the game's dxgi.dll, set to XeSS, GPU spoofing off, frame generation off."
          }
          checked={injectOn}
          disabled={!!busy || (!injectOn && !!injectBlock)}
          onChange={switchInject}
        />
      </PanelSectionRow>
      {!injectOn && !injectBlock && inj && inj.candidates.length > 0 && (
        <>
          <PanelSectionRow>
            <DropdownItem
              label="Game folder"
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
                  ? "This game is in OptiPatcher's list: DLSS appears in its menu without GPU spoofing."
                  : "Not in the plugin's list of OptiPatcher games."
              }
              checked={patcher}
              disabled={!!busy}
              onChange={setPatcher}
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
                ? "Through xess-xmx-linux's xmx-stock.sh in this game's launch options (when XMX for every game is off)."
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
      {(xmxOn || injectOn) && (r.proton_files?.igdext === "stock" || (r.prefix_files && !r.prefix_files.shim)) && (
        <PanelSectionRow>
          <ButtonItem
            layout="below"
            disabled={!!busy}
            description="Proton's own igdext64.dll is back (a Proton update?): XeSS cannot reach XMX until the shim is in place again."
            onClick={() => (injectOn ? switchInject(true) : switchXmx(true))}
          >
            Put the shim back
          </ButtonItem>
        </PanelSectionRow>
      )}
      <PanelSectionRow>
        <DropdownItem
          label="Frame generation"
          description="At most 4×. The game's menu still switches it on and off."
          rgOptions={FG_OPTIONS}
          selectedOption={fg}
          disabled={!!busy}
          onChange={(o) => saveSettings({ fg: o.data as number, xess_latest: latest })}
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
      {(busy || status) && <Row label={busy ? "Working" : "Result"} desc={busy ?? status} />}
    </PanelSection>
  );
}

function Content() {
  const [games, setGames] = useState<GameEntry[]>([]);
  const [choice, setChoice] = useState<number>(RUNNING);
  const [running, setRunning] = useState<number | null>(runningAppId());
  const [report, setReport] = useState<Report | null>(null);
  const [loading, setLoading] = useState(false);
  const [optionsUnread, setOptionsUnread] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [dev, setDev] = useState(false);

  const appId = choice === RUNNING ? running : choice;

  useEffect(() => {
    getPluginSettings().then((s) => setDev(!!s.dev_writes));
    listGames().then((g) => {
      if (Array.isArray(g)) setGames(g);
      else setError(g.error);
    });
    const reg = onAppLifetime(() => setTimeout(() => setRunning(runningAppId()), 500));
    return () => reg.unregister();
  }, []);

  const refresh = useCallback(async () => {
    setError(null);
    if (appId == null) {
      setReport(null);
      return;
    }
    setLoading(true);
    try {
      const opts = await readLaunchOptions(appId);
      setOptionsUnread(opts === null);
      const r = await gameReport(appId, opts ?? "", appId === running);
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

  const runningName = games.find((g) => g.appid === running)?.name;
  const options = [
    { data: RUNNING, label: running ? `Running: ${runningName ?? running}` : "Running game (none)" },
    ...games.map((g) => ({ data: g.appid, label: g.name })),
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
        {optionsUnread && <Row label="Launch options" desc="Steam did not answer: shown as empty." />}
        {appId == null && <Row label="No game" desc="Start a game or pick one above." />}
        {report && !report.found && <Row label="Not found" desc={report.error} />}
      </PanelSection>
      {report && report.found && (
        <>
          <DriverSection r={report} />
          <GameSection r={report} />
          <PackageSection r={report} />
          <LastRunSection r={report} />
        </>
      )}
      <ChangesSection r={report} running={running} dev={dev} onChanged={refresh} />
      <GlobalSection dev={dev} onChanged={refresh} />
      <PanelSection title="Developer">
        <PanelSectionRow>
          <ToggleField
            label="Developer: enable writes"
            description="Off by default. Lets the plugin download xess-xmx-linux and OptiScaler, change files in Protons, prefixes and game folders, Game Mode's environment, and launch options."
            checked={dev}
            onChange={async (v) => {
              const s = await setDevWrites(v);
              setDev(!!s.dev_writes);
            }}
          />
        </PanelSectionRow>
      </PanelSection>
      <PanelSection>
        <PanelSectionRow>
          <ButtonItem layout="below" onClick={() => refresh()} disabled={loading}>
            {loading ? "Reading…" : "Refresh"}
          </ButtonItem>
        </PanelSectionRow>
      </PanelSection>
    </>
  );
}

/** After each run: whether XeSS ran on XMX; at each start: what keeps it from XMX. Never silent. */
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
      const r = await runResult(appId, since - 5);
      if (!r.expects || r.error) return;
      if (r.status === "xmx") {
        toaster.toast({ title: "XeSS (XMX)", body: `${r.name}: XeSS ran on XMX.` });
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
