import { Field, Focusable } from "@decky/ui";
import { useState } from "react";
import { installedOverview, type Component, type DiskState, type FileChange, type GlobalStatus, type Inventory,
  type Mark, type SteamChange } from "../backend";
import { operations, useRefresh } from "../controller";
import { Button, Card, Disclosure, Group, Row, StatusMark } from "../controls";
import { checkedTime, Game } from "../panel";
import { readAppDetails } from "../steam";
import { Actions, componentAction, components } from "./actions";
import { Drivers } from "./drivers";
import { Destination, nextLaunch } from "./main";
import { UninstalledSection } from "./uninstalled";

const { act } = operations;
type Props = {
  r: Game | null; g: GlobalStatus | null; appId: number | null; name: string | null; destination?: Destination;
  actions: Actions; disabled: boolean; sharedLocked: boolean; refreshKey: string; refresh: () => void; busy: boolean;
  removeChanges: (id: number, name: string, preview: string) => Promise<string | null>;
};
const status: Record<DiskState, [Mark, string]> = {
  installed: ["pass", "Installed"], incomplete: ["fail", "Incomplete"], missing: ["fail", "Missing"],
  absent: ["neutral", "Not installed"], optional: ["neutral", "Not needed"], external: ["neutral", "Managed outside plugin"],
};
const purpose = {
  package: "Provides the XMX layer, launch tools and Stable driver.", igc: "Compiles GPU code for XMX.",
  sdk: "Supplies Intel's XeSS libraries.", optiscaler: "Routes DLSS or FSR to XeSS.",
  optipatcher: "Makes DLSS available in supported games.", bridge: "Connects DirectX 11 games to XeSS.",
  ffx: "Enables frame generation through the FidelityFX loader and providers.",
};
function size(bytes: number | null, absent = false) {
  if (bytes === null) return absent ? "—" : "Unknown";
  if (bytes < 1000) return `${bytes} B`;
  return bytes < 1e6 ? `${(bytes / 1000).toFixed(1)} KB` : `${(bytes / 1e6).toFixed(1)} MB`;
}

function ComponentRow({ c, checked, actions, locked }: { c: Component; checked: number; actions: Actions; locked: boolean }) {
  const [open, setOpen] = useState(false);
  const [mark, state] = status[c.state];
  const missing = c.state === "absent" || c.state === "missing" || c.state === "optional";
  const name = components[c.id];
  const removal = c.removal;
  return <Focusable flow-children="column" onCancel={e => { if (open) { e.stopPropagation(); setOpen(false); } }}>
    <Group flow-children="row" className="xs-component">
      <Button className="xs-summary" action={() => setOpen(!open)}>{name}<span>{open ? "⌄" : "›"}</span></Button>
      <span>{c.version ?? (missing ? "—" : "Unknown")}</span>
      <span>{size(c.bytes, missing)}</span>
      <span><StatusMark state={mark} /> {state}</span>
      {c.repair && <Button disabled={locked} label={`${componentAction(c)} ${name}`}
        action={() => act(`${componentAction(c)} ${name}…`, () => actions.repair(c.id, c), "package")}>{componentAction(c)}</Button>}
    </Group>
    {open && <div className="xs-inset xs-stack">
      <div>{purpose[c.id]} {c.bytes !== null && `${c.bytes.toLocaleString()} bytes · `}Checked {checkedTime(checked)}</div>
      {c.path && <div className="xs-muted">{c.path}</div>}
      {c.detail && <div className="xs-log">{c.detail}</div>}
      {removal && <div className="xs-line"><span>{removal.blocked}</span>
        <Button className="xs-danger xs-short" disabled={locked || !!removal.blocked}
          action={() => act("Removing…", () => actions.remove(c), "cleanup")}>
          {removal.unit === "package" ? "Remove package" : `Remove ${components[removal.unit]}`}
        </Button></div>}
    </div>}
  </Focusable>;
}

const areas = { game: "Game folder", prefix: "Proton prefixes", proton: "Proton files", session: "Game Mode",
  helper: "Launch helper", download: "Cached downloads" };
const kind = { added: "Added", replaced: "Replaced", generated: "Generated", required: "Expected" };
const condition = { missing: "Missing", modified: "Changed outside plugin", unreadable: "Couldn't read" };

function Files({ files }: { files: FileChange[] }) {
  const groups = new Map<string, FileChange[]>();
  for (const file of files) {
    const folder = file.area === "game" ? file.path.slice(0, file.path.lastIndexOf("/") + 1) : "";
    const key = folder || areas[file.area];
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key)!.push(file);
  }
  return <>{Array.from(groups, ([key, entries]) => <div key={key} className="xs-inset">
    <strong>{key}</strong>
    {entries.map((file, i) => <Field focusable highlightOnFocus key={i} label={<span className="xs-file xs-line">
      <span>{file.area === "game" ? file.path.slice(file.path.lastIndexOf("/") + 1) : file.path}</span>
      <span>{file.state === "present" ? kind[file.kind] : condition[file.state]}
        {file.backup && " · Original saved"}{file.shared && " · Shared"}</span>
    </span>} description={file.backup ?? undefined} />)}
  </div>)}</>;
}

function value(text: string | null, proton: boolean) {
  if (text === null) return "Couldn't read";
  if (proton) return text.replace("Proton - Experimental", "Proton Experimental") || "Steam default";
  return text || "Empty";
}
function summary(s: SteamChange, proton: boolean) {
  switch (s.state) {
    case "unreadable": return "Couldn't read";
    case "pending": return "Waiting for Steam";
    case "modified": return "Changed in Steam · Kept";
    case "manual": return "Set in Steam · Kept";
    case "unchanged": return "No changes";
    case "applied": return proton ? `${value(s.before, true)} → ${value(s.now, true)}` : `Added: ${s.changes.join(", ")}`;
  }
}

function SteamFields({ change, proton = false }: { change: SteamChange; proton?: boolean }) {
  return <div className="xs-inset xs-log">Before: {value(change.before, proton)}<br />Now: {value(change.now, proton)}
    {change.pending !== null && <><br />Pending: {value(change.pending, proton)}</>}</div>;
}

function ThisGame({ data, r, actions, disabled, name, destination, refresh, removeChanges }: Props & { data: NonNullable<Inventory["game"]> }) {
  const { files, options, proton, remove_blocked } = data;
  const count = files.filter(f => f.area === "game" && f.kind !== "required").length;
  const { game } = actions;
  const locked = disabled || !r || !!r.running;
  const repair = r?.checklist.some(row => row.action === "repair_replacement");
  const compat = r?.compat;
  const manual = r?.driver_state?.owner === "steam" && options.state === "applied";
  const preview = () => {
    const restore = (change: SteamChange, tool = false) => change.state === "applied" ?
      `Now: ${value(change.now, tool)} · Before plugin: ${value(change.before, tool)}` : summary(change, tool);
    return [`Launch options: ${restore(options)}`, `Proton: ${restore(proton, true)}`,
      ...files.filter(f => f.area === "game" && f.kind !== "required").map(f =>
        `${f.state !== "present" ? condition[f.state] : f.backup ? "Restore" : "Remove"}: ${f.path}`)].join("\n");
  };
  return <Card title={`This game · ${name}`}>
    <Disclosure title={`Game folder · ${count} ${count === 1 ? "change" : "changes"}`} focus={destination === "changes"}
      initiallyOpen={destination === "changes"}>
      {!count && <div className="xs-muted">No files added to this game.</div>}
      <Files files={files} />
      {repair && r && <Button disabled={locked || !!r.pending_options}
        action={() => act("Repairing replacement…", () => actions.repairReplacement(r), "game")}>Repair replacement</Button>}
    </Disclosure>
    <Disclosure title={`Launch options · ${summary(options, false)}${manual ? " · Driver set in Steam" : ""}`}
      initiallyOpen={destination === "options"} focus={destination === "options"}>
      <SteamFields change={options} />
      {r?.options_problems?.map(issue => <div className="xs-muted" key={issue}>{issue}</div>)}
      {options.state === "unreadable" && <Button action={refresh}>Retry</Button>}
      {r?.pending_options && options.state === "pending" && <Row>
        <Button disabled={locked} action={() => nextLaunch("Retrying…", () => game.retry(r.appid))}>Retry</Button>
        {r.pending_options.owner === "wrapper" && r.pending_options.kind === "on" && <Button disabled={locked}
          action={() => nextLaunch("Undoing…", () => game.undoPending(actions.editable(r)))}>Undo pending change</Button>}
      </Row>}
    </Disclosure>
    <Disclosure title={`Proton · ${summary(proton, true)}`}>
      <SteamFields change={proton} proton />
      {proton.state === "unreadable" && <Button action={refresh}>Retry</Button>}
      {r && compat && (proton.state === "applied" || proton.state === "modified") &&
        <Button disabled={locked || !!r.pending_options} action={() => nextLaunch("Checking Proton…", () => game.restoreProton(r.appid, compat))}>
          {proton.state === "modified" ? "Forget saved choice" : "Restore previous Proton"}
        </Button>}
    </Disclosure>
    <div className="xs-line"><span className="xs-muted">{remove_blocked}</span>
      <Button className="xs-danger xs-short" disabled={locked || !!remove_blocked || !r}
        action={() => act("Removing changes…", () => removeChanges(data.appid, name ?? "this game", preview()), "cleanup")}>
        Remove changes for this game
      </Button></div>
  </Card>;
}

export function Installed(props: Props) {
  const { appId, g, actions, sharedLocked, refreshKey, refresh, busy, destination } = props;
  const request = useRefresh(`${appId}:${refreshKey}`, async () => {
    const fields = appId === null ? null : await readAppDetails(appId);
    const result = await installedOverview(appId, fields?.options ?? null, fields?.tool ?? null);
    if ("error" in result) throw new Error(result.error);
    return result;
  });
  const inventory = request?.value;
  const { flows } = actions;
  return <Group flow-children="column" className="xs-stack xs-installed">
    <Card title="All games" action={<Button className="xs-refresh" disabled={busy || !request} action={refresh}>Refresh</Button>}>
      {g && <Drivers defaults={g.defaults} actions={actions} disabled={sharedLocked} initiallyOpen={destination === "default"} />}
      {g?.restart_needed && g.check?.ok !== false && <Button disabled={sharedLocked}
        action={() => act("Restarting…", flows.restart)}>Restart Game Mode</Button>}
      {request?.error ? <div role="alert">Couldn't read installed components. {request.error}</div> : !inventory ?
        <div>Checking installed components…</div> : <>
        <div className="xs-component xs-muted"><span>Name</span><span>Version</span><span>On disk</span><span>Status</span><span>Action</span></div>
        {inventory.components.map(c => <ComponentRow key={c.id} c={c} checked={inventory.checked_at} actions={actions} locked={sharedLocked} />)}
        <Disclosure title="Shared changes and downloads">
          <div className="xs-muted">Cached downloads · {size(inventory.cached_bytes)}</div>
          <Files files={inventory.shared} />
        </Disclosure>
      </>}
    </Card>
    {inventory?.game && inventory.game.appid === appId && <ThisGame {...props} data={inventory.game} />}
    <Card title="Cleanup">
      <UninstalledSection key={refreshKey} act={act} disabled={sharedLocked} flows={flows} />
      <div className="xs-line xs-divider"><span className="xs-muted">Undo the plugin's changes before uninstalling it.</span>
        <Button className="xs-danger xs-short" disabled={sharedLocked}
          action={() => act("Removing…", flows.removeEverything, "plugin")}>Remove everything</Button></div>
    </Card>
  </Group>;
}
