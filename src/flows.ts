import type {
  Dependent, DisableResult, ExeChoice, GameRestore, GlobalChange, GlobalStatus, Report, Result,
  SteamRestore, SteamValues, UninstalledGame,
} from "./backend";

type Backend = Pick<typeof import("./backend"),
  | "confirmOptions" | "retryPending" | "rememberCompatTool" | "forgetCompatTool"
  | "leftoverSize" | "forgetUninstalled" | "removeEverythingPlan" | "removeEverythingFinish"
  | "enableGame" | "disableGame" | "enableInject" | "disableInject" | "setFrameGeneration" | "setOverlay"
  | "updateGameSettings" | "dependents" | "globalEnable" | "globalDisable" | "restartGameMode"
  | "setupTools" | "setupPackage" | "checkInject" | "reconfigureInject"
>;
type Steam = Pick<typeof import("./steam"),
  "readAppDetails" | "readLaunchOptions" | "writeLaunchOptions" | "readCompatTool" | "writeCompatTool"
>;
export type Confirm = (title: string, description: string, action: string) => Promise<boolean>;
export type Running = (id?: number) => string | null;

function checked<T extends Result>(result: T): T {
  if (result.error) throw new Error(result.error);
  return result;
}

function answer(value: string | null): string {
  if (value === null) throw new Error("Steam did not answer; nothing confirmed.");
  return value;
}

function verify(actual: string | null, expected: string, field: string) {
  const value = answer(actual);
  if (value !== expected) throw new Error(`Steam did not confirm ${field}.`);
  return value;
}

function globalResult(result: GlobalChange, on: boolean) {
  const failures = result.steps?.filter((s) => !s.ok).map((s) => `${s.step}: ${s.detail}`) ?? [];
  const success = result.ok && !failures.length && !result.error;
  return [
    success ? `XMX for every game: ${on ? "on" : "off"}.` : "Could not finish changing XMX.",
    ...(failures.length ? failures : [result.error]),
    ...(result.shim?.notes ?? []),
    !success && result.restart_needed && "Restart Game Mode to apply.",
  ].filter(Boolean).join("\n");
}

export function createFlows(api: Backend, steam: Steam, confirm: Confirm, running: Running, guard = () => {}) {
  const options = async (id: number) => answer(await steam.readLaunchOptions(id, 3000, true));
  const tool = async (id: number) => answer(await steam.readCompatTool(id));
  const details = async (id: number) => {
    const fields = await steam.readAppDetails(id);
    return { options: answer(fields.options), tool: answer(fields.tool) };
  };

  function requireClosed(id?: number) {
    guard();
    const name = running(id);
    if (name) throw new Error(`Close ${name} first.`);
  }

  async function writeAndConfirm(id: number, edit: DisableResult) {
    if (!checked(edit).changed) return; // The backend already confirmed the fresh read.
    guard();
    const back = answer(await steam.writeLaunchOptions(id, edit.options));
    if (!checked(await api.confirmOptions(id, back)).ok) throw new Error("Steam did not confirm the launch options.");
  }

  async function retry(id: number) {
    const current = await options(id);
    guard();
    await writeAndConfirm(id, await api.retryPending(id, current));
    return "Launch options confirmed.";
  }

  async function setTool(id: number, expected: string, next: string) {
    if (await tool(id) !== expected) throw new Error("Proton changed in Steam. Kept the new choice.");
    requireClosed(id);
    verify(await steam.writeCompatTool(id, next), next, "the Proton change");
  }

  async function useExperimental(id: number) {
    const previous = await tool(id);
    const experimental = "proton_experimental";
    if (previous === experimental) return "Already using Proton Experimental.";
    requireClosed(id);
    checked(await api.rememberCompatTool(id, previous, experimental));
    await setTool(id, previous, experimental);
    return "Proton Experimental selected.";
  }

  async function restoreProton(id: number, compat: NonNullable<Report["compat"]>) {
    if (await tool(id) !== compat.set) {
      const forget = await confirm("Proton changed in Steam", "Your current choice will stay. Forget the saved Proton setting?", "Forget the record");
      if (!forget) return "Kept your Proton choice and the saved setting.";
      guard();
      checked(await api.forgetCompatTool(id));
      return "Kept your Proton choice. Forgot the saved setting.";
    }
    await setTool(id, compat.set, compat.previous);
    checked(await api.forgetCompatTool(id));
    return `Restored ${compat.previous_name}.`;
  }

  async function injectOff(id: number) {
    const { options: current, tool: proton } = await details(id);
    requireClosed(id);
    const result = await api.disableInject(id, current, false, proton);
    await writeAndConfirm(id, result);
    if (result.compat_restore !== undefined) {
      await setTool(id, proton, result.compat_restore);
      checked(await api.forgetCompatTool(id));
      return "XeSS replacement off. Previous Proton restored.";
    }
    return "XeSS replacement off.";
  }

  async function injectOn(r: Report, patcher: boolean, spoof: boolean) {
    const id = r.appid;
    requireClosed(id);
    const c = r.injection?.selected;
    if (!c) throw new Error("Choose the game executable in Advanced.");
    const opts = { exe_dir: c.dir, exe: c.exe, stamp: c.stamp, optipatcher: patcher, spoof };
    let current = await details(id);
    if (!r.injection?.tools.optiscaler) {
      checked(await api.checkInject(id, current.options, { ...opts, compat_tool: current.tool }));
      requireClosed(id);
      checked(await api.setupTools());
      current = await details(id);
    }
    requireClosed(id);
    await writeAndConfirm(id, await api.enableInject(id, current.options, { ...opts, compat_tool: current.tool }, false));
    return "XeSS replacement on.";
  }

  async function reconfigure(id: number, choice: ExeChoice, optipatcher: boolean, spoof?: boolean) {
    const { options: launch_options, tool: compat_tool } = await details(id);
    requireClosed(id);
    checked(await api.reconfigureInject(id, { ...choice, optipatcher, spoof, launch_options, compat_tool }));
    return "OptiScaler settings saved.";
  }

  async function overlay(id: number, on: boolean) {
    const current = await options(id);
    guard();
    await writeAndConfirm(id, await api.setOverlay(id, current, on));
    return on ? "Overlay enabled." : "Overlay disabled.";
  }

  async function frameGeneration(id: number, n: number) {
    const current = await options(id);
    requireClosed(id);
    const result = await api.setFrameGeneration(id, current, n);
    await writeAndConfirm(id, result);
    return [n ? `${n}× from the next start.` : "No override from the next start.", ...(result.notes ?? [])].join(" ");
  }

  async function saveLatest(id: number, latest: boolean) {
    const current = await options(id);
    guard();
    checked(await api.updateGameSettings(id, { xess_latest: latest }, current));
    return "Newer XeSS preference saved.";
  }

  async function gameOn(r: Report, latest: boolean) {
    const { options: current, tool: proton } = await details(r.appid);
    requireClosed(r.appid);
    const result = await api.enableGame(r.appid, current, { xess_latest: latest }, false, proton);
    await writeAndConfirm(r.appid, result);
    return ["XMX enabled for this game.", ...(result.notes ?? [])].join(" ");
  }

  async function globalOn(g: GlobalStatus, choice: number) {
    requireClosed();
    const driver = g.choices[choice];
    if (!driver?.supported) throw new Error("Choose a supported session driver in Advanced first.");
    if (!g.config.pkg && !await confirm("Switch on XMX for every game?",
      (g.package.ready ? "The downloads are already installed." :
        "Downloads xess-xmx-linux (26 MB), Intel's graphics compiler (35 MB) and the XeSS SDK (77 MB), skipping installed parts.") +
      " This changes shared Proton files. The setup stays until you choose Remove everything in Advanced, even if you uninstall the plugin. Restart Game Mode to apply.",
      "Switch on")) return null;
    requireClosed();
    if (!g.package.ready) checked(await api.setupPackage());
    const { kind, icd } = driver;
    requireClosed();
    return globalResult(await api.globalEnable({ kind, icd }), true);
  }

  async function stopOverrides(id: number, needs: Dependent["needs"]) {
    if (needs.includes("inject")) await injectOff(id);
    if (needs.includes("fg") || needs.includes("fsr_xess")) await frameGeneration(id, 0);
  }

  async function xmxOff(id?: number) {
    requireClosed(id);
    const games = await api.dependents(id === undefined ? "global" : `xmx:${id}`);
    if (!Array.isArray(games)) throw new Error(games.error);
    if (games.length && !await confirm(
      "Switch off XMX?",
      `These games would not start without XMX: ${games.map((g) => g.name).join(", ")}. Switch off their XeSS replacements and frame generation overrides too?`,
      "Switch them off too",
    )) return null;
    for (const game of games) {
      requireClosed(id);
      try {
        await stopOverrides(game.appid, game.needs);
      } catch (error) {
        throw new Error(`${game.name}: ${error instanceof Error ? error.message : error}`);
      }
    }
    if (id === undefined) {
      requireClosed();
      return globalResult(await api.globalDisable(), false);
    }
    const current = await options(id);
    requireClosed(id);
    await writeAndConfirm(id, await api.disableGame(id, current, false));
    return "XMX disabled for this game.";
  }

  async function undoPending(r: Report) {
    const s = r.settings;
    if (!s || r.pending_options?.kind !== "on") throw new Error("Already off. Retry to finish removing the launch options.");
    requireClosed(r.appid);
    if (s.inject) await injectOff(r.appid);
    if (s.fg || s.fsr_xess) await frameGeneration(r.appid, 0);
    if (s.overlay) await overlay(r.appid, false);
    if (s.xmx) await xmxOff(r.appid);
    return "Switched off this game's changes.";
  }

  async function restart() {
    requireClosed();
    if (!checked(await api.restartGameMode()).ok) throw new Error("Game Mode could not restart.");
    return "Restarting Game Mode.";
  }

  // A plan may be old by the time we reach this game. Never overwrite a later Steam edit.
  async function restoreFields(id: number, current: SteamValues, edits: Partial<SteamRestore>, allGames = false) {
    const { options_reset, compat_reset } = edits;
    const back: SteamValues = {};
    if (current.options != null) {
      const now = await options(id);
      if (options_reset != null && options_reset !== now) {
        verify(now, current.options, "the original launch options");
        requireClosed(allGames ? undefined : id);
        back.options = verify(await steam.writeLaunchOptions(id, options_reset), options_reset, "the launch options");
      } else back.options = now;
    }
    if (current.tool != null) {
      const now = await tool(id);
      if (compat_reset != null && compat_reset !== now) {
        verify(now, current.tool, "the original Proton choice");
        requireClosed(allGames ? undefined : id);
        back.tool = verify(await steam.writeCompatTool(id, compat_reset), compat_reset, "the Proton change");
      } else back.tool = now;
    }
    return back;
  }

  async function forget(game: UninstalledGame, whole: boolean) {
    const id = game.appid;
    if (whole) {
      const size = checked(await api.leftoverSize(id));
      if (!size.folder || size.folder !== game.folder) throw new Error("The game folder changed. Refresh and try again.");
      const bytes = size.folder_size.toLocaleString();
      if (!await confirm(`Delete ${game.name}'s leftover folder?`,
        `Permanently delete everything here, including your own files?\n${size.folder}\n${bytes} bytes`, "Delete folder")) return null;
    }
    let current = await details(id);
    while (true) {
      requireClosed(id);
      const result = checked(await api.forgetUninstalled(id, whole, current.options, current.tool));
      if (result.done) return `${game.name}: cleaned up.`;
      const back = await restoreFields(id, current, result);
      if (back.options === current.options && back.tool === current.tool) throw new Error("Steam settings did not change. Retry cleanup.");
      current = { options: answer(back.options ?? null), tool: answer(back.tool ?? null) };
    }
  }

  /** only: Remove changes for this game (its Steam restore alone). */
  async function plan(current?: Record<number, SteamValues>, only?: number) {
    const result = only !== undefined ? await api.removeEverythingPlan(current, only)
      : current ? await api.removeEverythingPlan(current) : await api.removeEverythingPlan();
    if ("error" in result) throw new Error(result.error);
    return result.steps.filter((s): s is GameRestore => s.step === "game");
  }

  async function readSteam(steps: GameRestore[]) {
    const current: Record<number, SteamValues> = {};
    const missing: string[] = [];
    for (const game of steps) {
      const values: SteamValues = {};
      if (game.needs_options && game.needs_tool) Object.assign(values, await steam.readAppDetails(game.appid));
      else if (game.needs_options) values.options = await steam.readLaunchOptions(game.appid, 3000, true);
      else if (game.needs_tool) values.tool = await steam.readCompatTool(game.appid);
      if (values.options === null || values.tool === null) missing.push(game.name);
      current[game.appid] = values;
    }
    if (missing.length) throw new Error(`Steam did not answer for ${missing.join(", ")}. Nothing removed.`);
    return current;
  }

  /** Remove changes for this game: the same two-phase Steam restore with read-back as removeEverything, then its
   *  files and records. Shared downloads, Game Mode's session and other games stay. */
  async function removeGameChanges(id: number, name: string) {
    requireClosed(id);
    if (!await confirm(`Remove changes for ${name}?`, "Put back this game's launch options, Proton and files as they were before the plugin. Shared downloads and Game Mode stay.", "Remove changes")) return null;
    const current = await readSteam(await plan(undefined, id));
    const confirmed: Record<number, SteamValues & { updated: number | null }> = {};
    for (const game of await plan(current, id)) {
      requireClosed(id);
      const back = await restoreFields(game.appid, current[game.appid], game);
      confirmed[game.appid] = { updated: game.updated, ...back };
    }
    requireClosed(id);
    const result = await api.removeEverythingFinish(confirmed, id);
    if (result.error && !result.left?.length) throw new Error(result.error);
    return [
      result.ok ? `${name}: the plugin's changes are removed.` : "Removal incomplete.",
      result.left?.length && "Steam did not confirm the restore.",
      ...(result.kept ?? []),
    ].filter(Boolean).join("\n");
  }

  async function removeEverything() {
    requireClosed();
    if (!await confirm("Remove everything?", "Switch off XMX, undo the plugin's changes in Steam and game folders, and remove its downloads. Games and plugin preferences stay. Game Mode may need a restart.", "Remove everything")) return null;
    const current = await readSteam(await plan());
    const games = await plan(current);
    const confirmed: Record<number, SteamValues & { updated: number | null }> = {};
    const errors: string[] = [];
    for (const game of games) {
      requireClosed();
      try {
        const back = await restoreFields(game.appid, current[game.appid], game, true);
        confirmed[game.appid] = { updated: game.updated, ...back };
      } catch (error) {
        errors.push(`${game.name}: ${error instanceof Error ? error.message : error}`);
      }
    }
    requireClosed();
    const result = await api.removeEverythingFinish(confirmed);
    const left = result.left?.map((id) => games.find((g) => g.appid === id)?.name ?? id);
    return [
      result.ok ? "Removed the plugin's changes and downloads." : "Removal incomplete.",
      left?.length ? `Steam did not confirm: ${left.join(", ")}.` : result.error,
      ...errors,
      result.global_change && globalResult(result.global_change, false),
      result.restart_needed && !result.global_change && "Restart Game Mode to apply.",
    ].filter(Boolean).join("\n");
  }

  return {
    writeAndConfirm, retry, undoPending, useExperimental, restoreProton, injectOn, injectOff, reconfigure, overlay,
    frameGeneration, saveLatest, gameOn, globalOn, xmxOff, restart, forget, removeEverything, removeGameChanges,
  };
}

export type Flows = ReturnType<typeof createFlows>;
