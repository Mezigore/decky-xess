import { PanelSectionRow, ProgressBarWithInfo } from "@decky/ui";
import type { Operation } from "./ops";

export function WorkRow({ op }: { op: Operation }) {
  if (!op.busy) return null;
  const p = op.progress;
  const percent = p?.total ? Math.min(100, p.done * 100 / p.total) : undefined;
  return (
    <PanelSectionRow>
      <ProgressBarWithInfo focusable={false} indeterminate={percent === undefined} nProgress={percent}
        sOperationText={p?.stage ?? op.busy} sTimeRemaining={percent === undefined ? "" : `${Math.floor(percent)}%`} />
    </PanelSectionRow>
  );
}
