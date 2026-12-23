import { Field, PanelSectionRow, ProgressBar } from "@decky/ui";
import type { Operation } from "./ops";
import { playerResult } from "./panel";

export function WorkRow({ op }: { op: Operation }) {
  if (!op.busy) return null;
  const p = op.progress;
  const percent = p?.total ? Math.min(100, p.done * 100 / p.total) : undefined;
  return (
    <PanelSectionRow>
      <Field focusable={false} childrenLayout="below" childrenContainerWidth="max" label={
        <span style={{ whiteSpace: "normal", overflowWrap: "anywhere" }}>
          {p?.stage ?? op.busy}{percent !== undefined && ` · ${Math.floor(percent)}%`}
        </span>}>
        <div style={{ width: "100%", minWidth: 0 }}>
          <ProgressBar focusable={false} indeterminate={percent === undefined} nProgress={percent} />
        </div>
      </Field>
    </PanelSectionRow>
  );
}

export function ResultRow({ status }: { status: string | null }) {
  return status ? <PanelSectionRow><Field label="Result" focusable={false}
    description={<span style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{playerResult(status)}</span>} />
  </PanelSectionRow> : null;
}
