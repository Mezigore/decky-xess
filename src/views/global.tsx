import { ButtonItem, PanelSection, PanelSectionRow } from "@decky/ui";

import { GlobalStatus, setupPackage, setupTools } from "../backend";
import { PanelDropdown } from "../dropdown";
import type { Act, Operation } from "../ops";
import { ResultRow, WorkRow } from "../progress";

/** Advanced: the session driver and downloads. */
export function GlobalAdvanced(props: {
  st: GlobalStatus;
  choice: number;
  setChoice: (i: number) => void;
  disabled: boolean;
  act: Act;
  op: Operation;
}) {
  const { st, choice, setChoice, disabled, act, op } = props;

  const chosen = st.choices[choice];
  return (
    <PanelSection title="XMX for every game">
      <PanelSectionRow>
        <PanelDropdown
          label="Session driver"
          description={
            chosen && !chosen.supported
              ? `Mesa ${chosen.mesa ?? "?"}: XMX isn't supported with this driver.`
              : st.config.enabled
                ? "Switch XMX for every game off to pick another driver."
                : "Game Mode's graphics driver. Games with a custom driver keep it."
          }
          rgOptions={st.choices.map((c, i) => ({
            data: i,
            label: `${c.label}${c.mesa ? ` (Mesa ${c.mesa})` : ""}${c.supported ? "" : " – no XMX"}`,
          }))}
          selectedOption={choice}
          disabled={disabled || st.config.enabled}
          onChange={(o) => setChoice(o.data as number)}
        />
      </PanelSectionRow>
      {!st.package.ready && (
        <PanelSectionRow>
          <ButtonItem
            layout="below"
            disabled={disabled}
            description="Downloads xess-xmx-linux, Intel's compiler and the XeSS SDK (about 146 MB)."
            onClick={() =>
              act("Setting up…", async () => {
                const r = await setupPackage();
                return r.error ?? "XMX downloads ready.";
              }, "package")
            }
          >
            Set up xess-xmx-linux
          </ButtonItem>
        </PanelSectionRow>
      )}
      {op.source === "package" && <WorkRow op={op} />}
      {!st.tools.optiscaler && (
        <PanelSectionRow>
          <ButtonItem
            layout="below"
            disabled={disabled}
            description={`OptiScaler ${st.tools.optiscaler_version} (70 MB) and OptiPatcher ${st.tools.optipatcher_version} from GitHub, sha256 checked.`}
            onClick={() =>
              act("Downloading…", async () => {
                const r = await setupTools();
                return r.error ?? `OptiScaler ready (its XeSS ${r.libxess ?? "?"}).`;
              }, "tools")
            }
          >
            Set up OptiScaler
          </ButtonItem>
        </PanelSectionRow>
      )}
      {op.source === "tools" && <WorkRow op={op} />}
      {(op.source === "package" || op.source === "tools") && <ResultRow status={op.status} />}
    </PanelSection>
  );
}
