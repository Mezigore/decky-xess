import { ToggleField } from "@decky/ui";
import { GlobalStatus, PluginSettings, setReadOnly, setupPackage, setupTools } from "../backend";
import { Button, Card, Choices } from "../controls";
import type { Flows } from "../flows";
import type { Act } from "../ops";
import { UninstalledSection } from "./uninstalled";

export function SessionDriver({ st, choice, setChoice, disabled, act }: {
  st: GlobalStatus; choice: number; setChoice: (i: number) => void; disabled: boolean; act: Act;
}) {
  const chosen = st.choices[choice];
  return <Card title="Session driver">
    <Choices description={chosen && !chosen.supported ? `Mesa ${chosen.mesa ?? "?"}: XMX isn't supported with this driver.`
      : st.config.enabled ? "Switch XMX for every game off to pick another driver."
      : "Game Mode's graphics driver. Games with a custom driver keep it."}
      options={st.choices.map((c) => `${c.label}${c.mesa ? ` (Mesa ${c.mesa})` : ""}${c.supported ? "" : " – no XMX"}`)}
      value={choice} disabled={disabled || st.config.enabled} select={setChoice} />
    {!st.package.ready && <div className="xs-stack xs-divider">
      <div className="xs-muted">Downloads xess-xmx-linux, Intel's compiler and the XeSS SDK (about 146 MB).</div>
      <Button disabled={disabled} action={() => act("Setting up…", async () => {
        const r = await setupPackage();
        return r.error ?? "XMX downloads ready.";
      }, "package")}>Set up xess-xmx-linux</Button>
    </div>}
    {!st.tools.optiscaler && <div className="xs-stack xs-divider">
      <div className="xs-muted">OptiScaler {st.tools.optiscaler_version} (70 MB) and OptiPatcher {st.tools.optipatcher_version} from GitHub, sha256 checked.</div>
      <Button disabled={disabled} action={() => act("Downloading…", async () => {
        const r = await setupTools();
        return r.error ?? `OptiScaler ready (its XeSS ${r.libxess ?? "?"}).`;
      }, "tools")}>Set up OptiScaler</Button>
    </div>}
  </Card>;
}

export function PluginControls({ refreshKey, settings, busy, disabled, running, act, flows }: {
  refreshKey: string; settings?: PluginSettings; busy: boolean; disabled: boolean; running: string | null; act: Act; flows: Flows;
}) {
  return <Card title="Plugin">
    <ToggleField label="Read-only mode" description={settings?.read_only
      ? "On · Changes blocked. Existing settings still apply." : "Off · Turn on to block changes from the plugin."}
      checked={!!settings?.read_only} disabled={busy || !settings || !!settings.error}
      onChange={(v) => act("Saving…", async () => {
        const s = await setReadOnly(v);
        return s.error ?? (s.read_only ? "Read-only mode on." : "Read-only mode off.");
      }, "plugin")} />
    <UninstalledSection key={refreshKey} act={act} disabled={disabled} flows={flows} />
    <div className="xs-stack xs-divider">
      <div className="xs-muted">{running ? `Close ${running} first` : "Undo the plugin's changes before uninstalling it."}</div>
      <Button className="xs-danger" disabled={disabled || !!running}
        action={() => act("Removing…", flows.removeEverything, "plugin")}>Remove everything</Button>
    </div>
  </Card>;
}
