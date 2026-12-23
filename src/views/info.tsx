import { Field, PanelSectionRow } from "@decky/ui";
import type { ReactNode } from "react";

export function Info(props: { label: string; desc?: ReactNode }) {
  return (
    <PanelSectionRow>
      <Field label={props.label} description={props.desc} focusable={false} />
    </PanelSectionRow>
  );
}
