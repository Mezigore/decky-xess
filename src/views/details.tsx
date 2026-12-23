import { Field, Focusable } from "@decky/ui";
import type { ReactNode } from "react";

import type { DllInfo, Report } from "../backend";
import { Button, Card } from "../controls";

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

function DriverSection({ r, action }: { r: Report; action: ReactNode }) {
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

function GameSection({ r }: { r: Report }) {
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
    <Card title="xess-xmx-linux">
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
    </Card>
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
    <Card title="Last run">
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
    </Card>
  );
}

export function Diagnostics({ r, unread, refresh, loading, status, children }: {
  r: Report | null; unread: boolean; refresh: () => void; loading: boolean; status: string | null; children: ReactNode;
}) {
  const action = <Button className="xs-refresh" disabled={loading} action={refresh}>Refresh</Button>;
  const route = r?.route === "plugin" ? "this plugin" : r?.route === "manual" ? "by hand (xess-xmx-linux's wrapper)" : "none";
  return <Focusable flow-children="column" className="xs-diagnostics">
    {status && <Row label="Last change" desc={status} />}
    {r?.found ? <>
      <Focusable flow-children="row" className="xs-columns">
        <DriverSection r={r} action={action} />
        <GameSection r={r} />
      </Focusable>
      <Focusable flow-children="row" className="xs-columns">
        <PackageSection r={r} />
        <LastRunSection r={r} />
      </Focusable>
      <Card title="Launch options">
        <Row label="Wrapper" value={unread ? "Steam did not answer" : route} desc={unread ? undefined :
          (r.launch_options || "(empty)") + (r.options_problems?.length ? ` (${r.options_problems.join("; ")})` : "")} />
      </Card>
    </> : <div className="xs-line">{loading ? "Reading game…" : "Choose a game for its diagnostics."}{action}</div>}
    <Focusable flow-children="row" className="xs-columns">{children}</Focusable>
  </Focusable>;
}
