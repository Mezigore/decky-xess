import { ButtonItem, DropdownItem, Field, PanelSection, PanelSectionRow } from "@decky/ui";
import { useEffect, useState } from "react";

import { GlobalStatus, removePackage, setupPackage, setupTools } from "./backend";

export function globalLine(st: GlobalStatus): { value: string; desc: string; error: boolean } {
  const c = st.config;
  const chk = st.check;
  if (c.enabled && chk && chk.ok === false) {
    return { value: "ERROR", desc: `XMX is OFF in this session: ${chk.reason}`, error: true };
  }
  if (c.enabled && st.active) return { value: "on", desc: chk?.reason ?? "", error: false };
  if (c.enabled) return { value: "on next start", desc: "Restart Game Mode to apply.", error: false };
  if (st.active) return { value: "off next start", desc: "Still active until Game Mode restarts.", error: false };
  return { value: "off", desc: "Games' XeSS runs on DP4a unless a game has XMX of its own (per game).", error: false };
}

/** Advanced: the global mode's state, the session's driver, the downloads. */
export function GlobalAdvanced(props: {
  st: GlobalStatus;
  choice: number;
  setChoice: (i: number) => void;
  onChanged: () => void;
}) {
  const { st, choice, setChoice, onChanged } = props;
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  useEffect(() => setMsg(null), [st.config.enabled]);

  const act = async (label: string, fn: () => Promise<string>) => {
    setBusy(label);
    setMsg(null);
    try {
      setMsg(await fn());
    } catch (e) {
      setMsg(String(e));
    } finally {
      setBusy(null);
      onChanged();
    }
  };

  const l = globalLine(st);
  const chosen = st.choices[choice];
  return (
    <PanelSection title="XMX for every game">
      <PanelSectionRow>
        <Field label="Global mode" description={l.desc} focusable={true} highlightOnFocus={false}>
          <span style={l.error ? { color: "#ff6b6b", fontWeight: "bold" } : {}}>{l.value}</span>
        </Field>
      </PanelSectionRow>
      <PanelSectionRow>
        <DropdownItem
          label="Session driver"
          description={
            chosen && !chosen.supported
              ? `Mesa ${chosen.mesa ?? "?"}: the layer has no table for it, XMX would not run.`
              : st.config.enabled
                ? "Switch XMX for every game off to pick another driver."
                : "The Intel Vulkan driver of Game Mode; a game's own VK_DRIVER_FILES still wins."
          }
          rgOptions={st.choices.map((c, i) => ({
            data: i,
            label: `${c.label}${c.mesa ? ` (Mesa ${c.mesa})` : ""}${c.supported ? "" : " – no XMX"}`,
          }))}
          selectedOption={choice}
          disabled={!!busy || st.config.enabled}
          onChange={(o) => setChoice(o.data as number)}
        />
      </PanelSectionRow>
      {!st.package.ready && (
        <PanelSectionRow>
          <ButtonItem
            layout="below"
            disabled={!!busy}
            description="Release 20261219 from GitHub (34 MB, sha256 checked), then Intel's compiler and XeSS SDK through the package's own scripts. The switches do this by themselves when needed."
            onClick={() =>
              act("Setting up…", async () => {
                const r = await setupPackage();
                return r.error ?? `xess-xmx-linux set up in ${r.dir}.`;
              })
            }
          >
            Set up xess-xmx-linux
          </ButtonItem>
        </PanelSectionRow>
      )}
      {!st.tools.optiscaler && (
        <PanelSectionRow>
          <ButtonItem
            layout="below"
            disabled={!!busy}
            description={`OptiScaler ${st.tools.optiscaler_version} (70 MB) and OptiPatcher ${st.tools.optipatcher_version} from GitHub, sha256 checked.`}
            onClick={() =>
              act("Downloading…", async () => {
                const r = await setupTools();
                return r.error ?? `OptiScaler ready (its XeSS ${r.libxess ?? "?"}).`;
              })
            }
          >
            Set up OptiScaler
          </ButtonItem>
        </PanelSectionRow>
      )}
      {st.package.present && !st.config.enabled && (
        <PanelSectionRow>
          <ButtonItem
            layout="below"
            disabled={!!busy}
            description="Undoes the plugin's files in Protons, prefixes and game folders, then deletes the package. Switch the plugin off in every game first."
            onClick={() =>
              act("Removing…", async () => {
                const r = await removePackage();
                return r.error ?? `Removed (${r.log.length} changes undone or deleted).`;
              })
            }
          >
            Remove xess-xmx-linux
          </ButtonItem>
        </PanelSectionRow>
      )}
      {(busy || msg) && (
        <PanelSectionRow>
          <Field label={busy ? "Working" : "Result"} description={busy ?? msg} focusable={true} />
        </PanelSectionRow>
      )}
    </PanelSection>
  );
}
