import { DropdownItem } from "@decky/ui";
import type { ComponentProps } from "react";

/** Even with the whole row, a nested executable path can take more than one line. */
export function PanelDropdown({ valueLabel, ...props }: ComponentProps<typeof DropdownItem> & { valueLabel?: string }) {
  return <DropdownItem {...props} layout="below" renderButtonValue={(value) => (
    <span style={{ whiteSpace: "normal", overflowWrap: "anywhere" }}>{valueLabel ?? value}</span>
  )} />;
}
