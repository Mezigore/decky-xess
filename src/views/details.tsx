import { ButtonItem, Field, Focusable, Navigation, PanelSection, PanelSectionRow, ScrollPanelGroup } from "@decky/ui";
import { CSSProperties, FC, ReactNode, useState } from "react";

import type { DllInfo, GameEntry, Report } from "../backend";
import { DETAILS, useOperations } from "../controller";
import { Button } from "../controls";

// TODO(part B): open the corresponding tab on the full XeSS page.
type Target = "games" | "settings" | "diagnostics";
let target: Target = "settings";
export function openDetails(view: Target) {
  target = view;
  Navigation.Navigate(DETAILS);
  Navigation.CloseSideMenus();
}

const Scroll = ScrollPanelGroup as unknown as FC<{ children: ReactNode; style: CSSProperties }>;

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

export function Details({ r, unread, games, id, choose, refresh, loading, error, children }: {
  r: Report | null; unread: boolean; games: GameEntry[]; id: number | null; choose: (id: number) => void;
  refresh: () => void; loading: boolean; error?: string; children: ReactNode;
}) {
  const [view, setView] = useState(target);
  const { status, busy } = useOperations();
  const diagnostics = r?.found && <>
    <DriverSection r={r} />
    <GameSection r={r} unread={unread} />
    <PackageSection r={r} />
    <LastRunSection r={r} />
  </>;
  return (
    <div style={{ height: "100vh", padding: "40px 0 42px", boxSizing: "border-box", background: "#131922" }}>
      <Scroll style={{ height: "100%", overflowY: "auto" }}>
        <Focusable flow-children="column" style={{ padding: "8px 7% 22px" }}>
          <PanelSection title={view === "games" ? "Choose a game" : `XeSS · ${r?.name ?? id ?? "Diagnostics"}`}>
            {view !== "games" && <PanelSectionRow>
              <ButtonItem layout="below" disabled={loading || !!busy} onClick={refresh}>
                {loading ? "Reading…" : "Refresh"}
              </ButtonItem>
            </PanelSectionRow>}
            {(error || r?.error) && <Row label="Error" desc={error ?? r?.error} />}
            {status && view !== "games" && <Row label="Last change" desc={status} />}
          </PanelSection>
          {view === "games" ? <div className="xs-stack">
            {!games.length && !error && <div className="xs-muted">{loading ? "Reading library…" : "No games found"}</div>}
            {games.map((game) => <Button key={game.appid} active={game.appid === id} disabled={!!busy}
              action={() => { choose(game.appid); setView("settings"); }}>{game.name}</Button>)}
          </div> : <>
            {view === "diagnostics" && diagnostics}
            {children}
            {view === "settings" && diagnostics}
          </>}
        </Focusable>
      </Scroll>
    </div>
  );
}
