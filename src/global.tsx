import { ButtonItem, DropdownItem, PanelSection, PanelSectionRow } from "@decky/ui";

import { GlobalStatus, setupPackage, setupTools } from "./backend";
import type { Act, Operation } from "./ops";
import { WorkRow } from "./progress";
import type { Flows } from "./flows";

/** Advanced: the session driver and downloads. */
export function GlobalAdvanced(props: {
  st: GlobalStatus;
  choice: number;
  setChoice: (i: number) => void;
  disabled: boolean;
  act: Act;
  op: Operation;
  flows: Flows;
  running: string | null;
}) {
  const { st, choice, setChoice, disabled, act, flows, running } = props;

  const chosen = st.choices[choice];
  return (
    <PanelSection title="XMX for every game">
      <PanelSectionRow>
        <DropdownItem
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
      {props.op.source === "package" && <WorkRow op={props.op} />}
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
      {props.op.source === "tools" && <WorkRow op={props.op} />}
      {st.package.present && !st.config.enabled && (
        <PanelSectionRow>
          <ButtonItem
            layout="below"
            disabled={disabled || !!running}
            description={running ? `Close ${running} first` : "Undoes the plugin's files in Proton and game folders, then deletes the package. Switch the plugin off in every game first."}
            onClick={() => act("Removing…", flows.removePackage)}
          >
            Remove xess-xmx-linux
          </ButtonItem>
        </PanelSectionRow>
      )}
    </PanelSection>
  );
}
