import {
  ButtonItem,
  DropdownItem,
  Field,
  PanelSection,
  PanelSectionRow,
  staticClasses,
} from "@decky/ui";
import { definePlugin } from "@decky/api";
import { ReactNode, useCallback, useEffect, useState } from "react";
import { FaMicrochip } from "react-icons/fa";

import { DllInfo, GameEntry, Report, gameReport, listGames } from "./backend";
import { onAppLifetime, readLaunchOptions, runningAppId } from "./steam";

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
  const extra = [l.hook_last ? `hook log: ${l.hook_last}` : "", ...l.journal].filter(Boolean).join("\n");
  return (
    <PanelSection title="Last run">
      <Row label="Result" value={l.status === "xmx" || l.status === "xmx_other" ? "XMX" : l.status} desc={l.text} />
      {extra && <Row label="Logs" desc={<span style={{ whiteSpace: "pre-wrap" }}>{extra}</span>} />}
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

  const appId = choice === RUNNING ? running : choice;

  useEffect(() => {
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

export default definePlugin(() => {
  return {
    name: "XeSS (XMX)",
    titleView: <div className={staticClasses.Title}>XeSS (XMX)</div>,
    content: <Content />,
    icon: <FaMicrochip />,
  };
});
