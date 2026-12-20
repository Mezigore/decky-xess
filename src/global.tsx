import { ButtonItem, DropdownItem, Field, PanelSection, PanelSectionRow, ToggleField } from "@decky/ui";
import { useEffect, useState } from "react";

import {
  GlobalStatus,
  globalDisable,
  globalEnable,
  globalStatus,
  removePackage,
  restartGameMode,
  setupPackage,
  setupTools,
} from "./backend";

function line(st: GlobalStatus): { value: string; desc: string; error: boolean } {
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

/** XeSS on XMX for every game of the session, the session's driver, and the downloads. */
export function GlobalSection(props: { dev: boolean; onChanged: () => void }) {
  const { dev, onChanged } = props;
  const [st, setSt] = useState<GlobalStatus | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [choice, setChoice] = useState(0);

  const load = async () => {
    const s = await globalStatus();
    if (s.error) {
      setMsg(s.error);
      return;
    }
    setSt(s);
    const i = s.choices.findIndex(
      (c) => c.kind === s.config.driver.kind && (c.kind === "system" || c.icd === s.config.driver.icd),
    );
    setChoice(i >= 0 ? i : 0);
  };
  useEffect(() => {
    load();
  }, []);

  const act = async (label: string, fn: () => Promise<string>) => {
    setBusy(label);
    setMsg(null);
    try {
      setMsg(await fn());
    } catch (e) {
      setMsg(String(e));
    } finally {
      setBusy(null);
      await load();
      onChanged();
    }
  };

  if (!st) return msg ? <PanelSection title="XMX for every game">{msg}</PanelSection> : null;
  const l = line(st);
  const chosen = st.choices[choice];

  return (
    <PanelSection title="XMX for every game">
      <PanelSectionRow>
        <Field label="Global mode" description={l.desc} focusable={true} highlightOnFocus={false}>
          <span style={l.error ? { color: "#ff6b6b", fontWeight: "bold" } : {}}>{l.value}</span>
        </Field>
      </PanelSectionRow>
      {dev && (
        <>
          <PanelSectionRow>
            <DropdownItem
              label="Session driver"
              description={
                chosen && !chosen.supported
                  ? `Mesa ${chosen.mesa ?? "?"}: the layer has no table for it, XMX would not run.`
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
          <PanelSectionRow>
            <ToggleField
              label="XMX for every game"
              description="The layer for every game of Game Mode, the shim in every Proton and prefix, a watcher for Proton updates, a check before each start of Game Mode."
              checked={st.config.enabled}
              disabled={!!busy || (!st.config.enabled && (!st.package.ready || !chosen?.supported))}
              onChange={(on) =>
                act(on ? "Switching on…" : "Switching off…", async () => {
                  const res = on
                    ? await globalEnable({ kind: chosen.kind, icd: chosen.icd })
                    : await globalDisable();
                  return res.error ?? (on ? "On: restart Game Mode to apply." : "Off: restart Game Mode to apply.");
                })
              }
            />
          </PanelSectionRow>
          {st.restart_needed && (
            <PanelSectionRow>
              <ButtonItem
                layout="below"
                disabled={!!busy}
                description="Steam and the game in front close; Game Mode comes back in a few seconds."
                onClick={() =>
                  act("Restarting…", async () => {
                    const r = await restartGameMode();
                    return r.error ?? (r.ok ? "Restarting Game Mode." : "Restart failed.");
                  })
                }
              >
                Restart Game Mode now
              </ButtonItem>
            </PanelSectionRow>
          )}
          {!st.package.ready && (
            <PanelSectionRow>
              <ButtonItem
                layout="below"
                disabled={!!busy}
                description="Release 20261219 from GitHub (34 MB, sha256 checked), then Intel's compiler and XeSS SDK through the package's own scripts."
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
                description={`OptiScaler ${st.tools.optiscaler_version} (70 MB) and OptiPatcher ${st.tools.optipatcher_version} from GitHub, sha256 checked; nothing goes into a game until you switch it on there.`}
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
                description="Undoes the plugin's files in Protons and prefixes, then deletes the package. Switch the plugin off in every game first."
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
        </>
      )}
      {(busy || msg) && (
        <PanelSectionRow>
          <Field label={busy ? "Working" : "Result"} description={busy ?? msg} focusable={true} />
        </PanelSectionRow>
      )}
    </PanelSection>
  );
}
