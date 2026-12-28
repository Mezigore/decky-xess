import * as api from "../backend";
import type { ChangeReply, Component, ComponentId, DriverPicker, GameChoice, GlobalChange, GlobalStatus,
  ObservedDriver, Option, Report } from "../backend";
import { operations, readGame } from "../controller";
import type { Confirm, Flows } from "../flows";
import type { Game } from "../panel";
import * as steam from "../steam";

export const driverNames = { system: "System", stable: "Stable", main: "Mesa main", custom: "Custom" };
export const components = {
  package: "xess-xmx-linux", igc: "Intel compiler (IGC)", sdk: "XeSS SDK", optiscaler: "OptiScaler",
  optipatcher: "OptiPatcher", bridge: "DX11 bridge", ffx: "AMD FidelityFX loader",
};
export const applies = { now: "Now", next_launch: "Next launch", restart: "After Game Mode restarts" };

export function driverName(d?: ObservedDriver | null) {
  return d ? [driverNames[d.id], d.mesa ?? (d.id === "custom" ? "Unknown" : null)].filter(Boolean).join(" ") : "Unknown";
}

export function inherited(picker: DriverPicker) {
  const { active, selected, saved, restart_needed } = picker.defaults;
  return saved && restart_needed ? picker.choices.find(c => c.id === selected) : active;
}

function globalResult(result: GlobalChange) {
  const failure = result.steps?.find(s => !s.ok);
  if (result.error || failure || !result.ok) throw new Error(result.error || failure?.detail || "Couldn't change Game Mode.");
  return `Saved · ${result.restart_needed === false ? applies.now : applies.restart}`;
}

function changed(reply: ChangeReply, message: string) {
  if ("error" in reply) throw new Error(reply.error);
  return [reply.left.length ? "Partly complete" : message, applies[reply.applies]].join(" · ") +
    (reply.left.length ? `\nKept: ${reply.left.join(", ")}` : "");
}

export function componentAction(c: Component) {
  return c.update ? "Update" : c.state === "absent" || c.state === "optional" ? "Install" : "Repair";
}

const packageDownload = "xess-xmx-linux (26 MB), Intel's compiler (35 MB) and the XeSS SDK (77 MB)";
const downloads = {
  package: "xess-xmx-linux (26 MB)", igc: "Intel's compiler (35 MB)", sdk: "the XeSS SDK (77 MB)",
  optiscaler: "OptiScaler (70 MB)", optipatcher: "OptiPatcher (108 KB)",
  bridge: "the bridge from xess-xmx-linux (26 MB)", ffx: "the loader and its providers (size unknown)",
};

// Only the editable fields used by the existing game flows. Never substitute an empty Steam setting.
function editable(r: Game): Report {
  const { appid, settings, injection, pending_options, launch_options } = r;
  if (launch_options === null) throw new Error("Steam didn't return the launch options.");
  return { appid, found: true, settings, injection, pending_options, launch_options };
}

export function createActions(confirm: Confirm, game: Flows, flows: Flows, guard: () => void, revision: number) {
  async function check(id?: number) {
    const settings = await api.getPluginSettings();
    if (settings.error || settings.read_only !== false) throw new Error(settings.error || "Read-only mode is on in Diagnostics.");
    if (id !== undefined) guard();
    if (revision !== operations.snapshot().revision) throw new Error("Settings changed. Check them and try again.");
    const running = steam.runningTitle(id);
    if (running) throw new Error(`Close ${running} to make changes.`);
  }

  async function picker(id: number | null, options: string | null) {
    const p = await api.driverChoices(id, options);
    if ("error" in p) throw new Error(p.error);
    if (id !== null && p.game?.appid !== id) throw new Error("Couldn't read this game's driver.");
    return p;
  }

  async function pin(r: Game, choice: GameChoice) {
    const id = r.appid;
    const before = await steam.readLaunchOptions(id, 3000, true);
    if (before === null || before !== r.launch_options) throw new Error("Launch options changed or unavailable. Review launch options.");
    const p = await picker(id, before);
    const current = p.game!;
    if (current.selected === choice) return null;
    if (current.blocked) throw new Error(current.blocked);
    const target = p.choices.find(c => c.id === choice);
    if (choice !== "default" && (!target?.available || target.xmx !== true)) throw new Error(target?.reason || "Check driver support first.");
    const after = choice === "default" ? `Use default · ${driverName(inherited(p))}` : driverName(target);
    const manual = current.owner === "steam";
    if (manual && !await confirm("This driver was set in Steam.",
      `Replace it for ${r.name}?\nBefore: ${before}\nAfter: ${after} · Next launch`, "Replace driver")) return null;
    const unchanged = async () => {
      if (await steam.readLaunchOptions(id, 3000, true) !== before) throw new Error("Launch options changed in Steam. Kept the new options.");
      await check(id);
    };
    await unchanged();
    const edit = await api.setGameDriver(id, choice, before, manual, false);
    if ("error" in edit) throw new Error(edit.error);
    if (edit.changed) await unchanged();
    await game.writeAndConfirm(id, edit);
    return `${after} saved · Next launch`;
  }

  async function setDefault(choice: Option) {
    if (!await confirm(`Use ${driverName(choice)} for all games?`,
      "Games with their own driver keep it. Restart Game Mode to apply.", "Use driver")) return null;
    await check();
    return globalResult(await api.setDefaultDriver(choice.id));
  }

  async function session(g: GlobalStatus, on: boolean) {
    await check();
    if (!on) {
      const result = await flows.xmxOff();
      return result && `${result}\n${applies.restart}`;
    }
    const { choices, defaults } = await picker(null, null);
    const driver = choices.find(c => c.id === defaults.selected);
    if (!driver?.available || driver.xmx === false) {
      throw new Error(`${driverNames[defaults.selected]} ${driver?.available ? "doesn't support XMX" : "is unavailable"}. Choose another default.`);
    }
    const download = g.package.ready ? "" : `Downloads ${packageDownload}, skipping installed parts. `;
    if (!await confirm("Switch on XMX for every game?", `${download}Use ${driverName(driver)} as the default. ` +
      "Games with their own driver keep it. This changes shared Proton files. Undo in Installed. Restart Game Mode to apply.", "Switch on")) return null;
    if (!g.package.ready) {
      await check();
      const setup = await api.setupPackage();
      if (setup.error) throw new Error(setup.error);
    }
    const ready = (await picker(null, null)).choices.find(c => c.id === driver.id);
    if (!ready?.available || ready.xmx !== true) throw new Error(ready?.reason || "Choose a default driver with XMX support.");
    await check();
    return globalResult(await api.globalEnable(driver.id));
  }

  async function repair(id: ComponentId, item?: Component) {
    if (!item) {
      const inventory = await api.installedOverview(null, null, null);
      if ("error" in inventory) throw new Error(inventory.error);
      item = inventory.components.find(c => c.id === id);
    }
    if (!item?.repair) throw new Error("Check the package in Installed first.");
    const verb = componentAction(item);
    const unit = id === "package" && (item.update || !item.path) ? packageDownload : downloads[id];
    if (!await confirm(`${verb} ${components[id]}${item.update ? ` to ${item.update}` : ""}?`,
      `Downloads ${unit} if needed. Reuses verified downloads. Game copies stay as they are.`, verb)) return null;
    await check();
    const reply = await api.repairComponent(id);
    return changed(reply, `${components[id]} ready`) + ("applies" in reply && reply.applies === "now" && !reply.left.length ? " · Used next launch" : "");
  }

  async function remove(c: Component) {
    const removal = c.removal;
    if (!removal || removal.blocked) throw new Error(removal?.blocked || "Can't remove this component separately.");
    const name = components[removal.unit];
    if (!await confirm(`Remove ${name}?`, removal.unit === "package" ?
      "Removes the package, Stable driver, compiler, XeSS SDK, DX11 bridge and any bundled loader files." :
      "Removes this component and its cached download.", "Remove")) return null;
    await check();
    return changed(await api.removeComponent(removal.unit), `${name} removed`);
  }

  async function repairProton(r: Game) {
    const name = (r.proton_name || r.proton_files?.name || "Proton").replace("Proton - Experimental", "Proton Experimental");
    const before = await steam.readAppDetails(r.appid);
    if (before.tool === null || before.options === null || before.options !== r.launch_options ||
      before.tool !== r.compat_tool) throw new Error("Steam settings changed or unavailable. Refresh first.");
    if (!await confirm("Repair Proton setup?", `Updates shared files for ${name} and this game's Proton setup. Used next launch.`, "Repair")) return null;
    const current = await steam.readAppDetails(r.appid);
    if (before.tool !== current.tool || before.options !== current.options) throw new Error("Steam settings changed. Refresh first.");
    await check();
    guard();
    return changed(await api.repairProton(r.appid, before.options, before.tool, false), `${name} repaired`);
  }

  async function replacement(r: Game, on: boolean, patcher: boolean, spoof: boolean) {
    if (!on) return game.injectOff(r.appid);
    if (!r.injection?.tools.optiscaler) {
      if (!await confirm("Install replacement tools?", "Downloads OptiScaler (70 MB) and OptiPatcher (108 KB) for shared use. Applies next launch.", "Install")) return null;
      await check();
    }
    return game.injectOn(editable(r), patcher, spoof);
  }

  async function repairReplacement(r: Game) {
    const c = r.injection?.selected;
    if (!c || !r.settings?.inject) throw new Error("Choose the game executable first.");
    await game.reconfigure(r.appid, { exe_dir: c.dir, exe: c.exe, stamp: c.stamp }, r.settings.optipatcher, r.settings.spoof);
    const { reply } = await readGame(r.appid, { details: true });
    guard();
    if (!reply.found) throw new Error("Couldn't check the game files after repair.");
    const upscaler = reply.checklist.find(row => row.id === "upscaler");
    if (upscaler?.state !== "pass") throw new Error(upscaler?.text ?? "Couldn't verify the replacement.");
    return "Replacement repaired now · Next launch";
  }

  return { game, flows, pin, setDefault, session, repair, remove, repairProton, replacement, repairReplacement, editable };
}

export type Actions = ReturnType<typeof createActions>;
