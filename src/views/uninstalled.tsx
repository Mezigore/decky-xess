import { ToggleField } from "@decky/ui";
import { useState } from "react";

import * as backend from "../backend";
import { operations, useRefresh } from "../controller";
import { Button, Choices } from "../controls";
import type { Flows } from "../flows";
import type { Act } from "../ops";

export function UninstalledSection(props: { act: Act; disabled: boolean; flows: Flows }) {
  const [open, setOpen] = useState(false);
  const [selected, select] = useState<number>();
  const request = useRefresh("uninstalled", backend.listUninstalled);
  const list = request?.value;
  if (!Array.isArray(list)) {
    const error = request?.error ?? list?.error;
    return <div className="xs-muted">Uninstalled games · {error ?? "Checking…"}</div>;
  }
  const u = list.find((item) => item.appid === selected) ?? list[0];
  if (!u) return <div className="xs-muted">Uninstalled games · Nothing to clean up</div>;
  return (
    <div className="xs-stack">
      <Button action={() => setOpen(!open)}>Uninstalled games ({list.length}) {open ? "▾" : "▸"}</Button>
      {open && (
        <>
          <Choices value={list.indexOf(u)} disabled={props.disabled} options={list.map((item) => item.name)}
            select={(i) => { operations.clearStatus(); select(list[i].appid); }} />
          <Leftover key={u.appid} u={u} {...props} />
        </>
      )}
    </div>
  );
}

function Leftover({ u, act, disabled, flows }: { u: backend.UninstalledGame; act: Act; disabled: boolean; flows: Flows }) {
  const [whole, setWhole] = useState(false);
  const size = useRefresh(String(u.appid), async () => u.folder ? backend.leftoverSize(u.appid) : null);
  const known = size?.value?.folder === u.folder && !size?.value?.error;
  return (
    <>
      {u.folder && (
        <ToggleField label="Also remove the whole leftover folder" checked={whole} disabled={disabled || !known}
            description={known ? `${size?.value?.folder_size.toLocaleString()} bytes, including any personal files.`
              : size?.error ?? size?.value?.error ?? "Checking size…"} onChange={setWhole} />
      )}
      <div className="xs-muted">Undo Steam changes and remove the plugin's records and {u.plugin_files.length} leftover files.</div>
      <Button className="xs-danger" disabled={disabled} action={() => act("Cleaning up…", () => flows.forget(u, whole), "cleanup")}>
        Forget and clean up
      </Button>
    </>
  );
}
