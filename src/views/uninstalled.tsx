import { ButtonItem, PanelSection, PanelSectionRow, ToggleField } from "@decky/ui";
import { useState } from "react";

import * as backend from "../backend";
import { operations, useRefresh } from "../controller";
import { PanelDropdown } from "../dropdown";
import type { Flows } from "../flows";
import type { Act, Operation } from "../ops";
import { ResultRow, WorkRow } from "../progress";
import { Info } from "./info";

export function UninstalledSection(props: { act: Act; disabled: boolean; flows: Flows; op: Operation }) {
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
