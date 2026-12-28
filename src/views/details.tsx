import { Field, ToggleField } from "@decky/ui";
import type { ReactNode } from "react";

import { DllInfo, PluginSettings, setReadOnly } from "../backend";
import { Button, Card, Group } from "../controls";
import { operations } from "../controller";
import { checkedTime, Game, runInterval } from "../panel";
import { driverName } from "./actions";

function short(path: string | null | undefined, home?: string): string {
  if (!path) return "";
  return home && path.startsWith(home + "/") ? "~" + path.slice(home.length) : path;
}

/** Separate focus stops keep even a very long launch command or log readable with the D-pad. */
function Row({ label, value, desc }: { label: string; value?: ReactNode; desc?: string }) {
  const chunks = desc?.split("\n").flatMap((line) => line.match(/.{1,320}/gu) ?? []) ?? [];
  return (
    <>
      {(chunks.length ? chunks : [""]).map((text, i) => (
        <Field key={i} focusable highlightOnFocus childrenLayout="below"
          label={i === 0 && <span className="xs-detail"><b>{label}</b><span>{value}</span></span>}
          description={text && <span className="xs-log">{text}</span>} />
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

function DriverSection({ r, action }: { r: Game; action: ReactNode }) {
  const d = r.driver;
  const s = r.support;
  const p = r.proton;
  if (!d || !s) return null;
  const mesa = d.mesa ? `Mesa ${d.mesa.version}${d.mesa.git ? ` (git-${d.mesa.git})` : ""}` : "unknown";
  return (
    <Card title="Driver" action={action}>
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
      <Row label="Proton" value={p?.name ? `${p.name} ${p.version ?? ""}` : "not run yet"}
        desc={p?.configured ? `Steam setting: ${p.configured}` : undefined} />
    </Card>
  );
}

function GameSection({ r }: { r: Game }) {
  const f = r.files;
  if (!f) return null;
  const ac = f.anticheat.map((a) => a.name).join(", ");
  return (
    <Card title="Game files">
      <Row label="Install folder" desc={r.install_path} />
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
    </Card>
  );
}

function ProtonSection({ r }: { r: Game }) {
  const pf = r.proton_files;
  const xf = r.prefix_files;
  const hook = pf
    ? { ours: "the plugin's hook", other: `hook of ${short(pf.hook_package, r.home)}`, user: "your own user_settings.py", none: "no hook" }[pf.hook]
    : "";
  return (
    <Card title="Proton and prefix">
      <Row label="Proton" value={r.proton_name ?? pf?.name ?? "Unknown"} desc={r.proton?.dir} />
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
    </Card>
  );
}

function LastRunSection({ r }: { r: Game }) {
  const l = r.last_run;
  if (!l) return null;
  const opti = l.optiscaler?.lines ?? [];
  const extra = [l.hook_last ? `hook log: ${l.hook_last}` : "", ...(l.journal ?? []), ...opti.map((x) => `OptiScaler: ${x}`)]
    .filter(Boolean)
    .join("\n");
  return (
    <Card title="Last run" action={<span className="xs-caption">{runInterval(l)}</span>}>
      <Row label="Evidence" value={l.time && `Checked ${checkedTime(l.time)}`} desc={l.text} />
      <Row label="Driver at launch" value={`Selected: ${driverName(l.driver)}`} />
      <Row label="API" value={`${l.api?.toUpperCase() ?? "Unknown"} · Planned ${l.planned_api?.toUpperCase() ?? "unknown"}`} />
      <Row label="Kernel" value={{ matched: l.gpu_hang ? `GPU hang at ${checkedTime(l.gpu_hang.time)}` : "Matched",
        clear: "No matching hang", unavailable: "GPU log unavailable", ambiguous: "Couldn't link a GPU reset to this game.",
        not_checked: "Not checked" }[l.gpu_check]} desc={l.gpu_hang?.lines.join("\n")} />
      {extra && <Row label="Logs" desc={extra} />}
    </Card>
  );
}

export function Diagnostics({ r, refresh, loading, status, settings }: {
  r: Game | null; refresh: () => void; loading: boolean; status: string | null; settings?: PluginSettings;
}) {
  const unread = r?.launch_options == null;
  const action = <Button className="xs-refresh" disabled={loading} action={refresh}>Refresh</Button>;
  const route = r?.route === "plugin" ? "this plugin" : r?.route === "manual" ? "by hand (xess-xmx-linux's wrapper)" : "none";
  return <Group flow-children="column" className="xs-diagnostics">
    {status && <Row label="Last change" desc={status} />}
    {r?.found ? <>
      <Group flow-children="row" className="xs-columns">
        <DriverSection r={r} action={action} />
        <GameSection r={r} />
      </Group>
      <Group flow-children="row" className="xs-columns">
        <ProtonSection r={r} />
        <LastRunSection r={r} />
      </Group>
      <Card title="Launch options">
        <Row label="Wrapper" value={unread ? "Steam did not answer" : route} desc={unread ? undefined :
          (r.launch_options || "(empty)") + (r.options_problems?.length ? ` (${r.options_problems.join("; ")})` : "")} />
      </Card>
    </> : <div className="xs-line">{loading ? "Reading game…" : "Choose a game for its diagnostics."}{action}</div>}
    <Card title="Plugin">
      <ToggleField label="Read-only mode" description="Now · Block changes from the plugin. Existing settings still apply."
        checked={!!settings?.read_only} disabled={loading || !settings || !!settings.error}
        onChange={v => operations.act("Saving…", async () => {
          const s = await setReadOnly(v);
          return s.error ?? `Read-only mode ${s.read_only ? "on" : "off"} · Now`;
        }, "plugin")} />
    </Card>
  </Group>;
}
