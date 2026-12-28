const { test, after } = require("node:test");
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { mkdtempSync, rmSync } = require("node:fs");
const { tmpdir } = require("node:os");
const { join } = require("node:path");

const out = mkdtempSync(join(tmpdir(), "decky-xess-test-"));
after(() => rmSync(out, { recursive: true }));
execFileSync("tsc", ["-p", ".", "--module", "commonjs", "--outDir", out], { stdio: "inherit" });
const { createRequest, sharePending } = require(join(out, "request.js"));
const { readFields } = require(join(out, "appDetails.js"));
const { createOperations } = require(join(out, "ops.js"));
const { createFlows } = require(join(out, "flows.js"));
const { nextStep, injectionBlock, newerXeSS, headline } = require(join(out, "panel.js"));
const { launchNotice, runNotice } = require(join(out, "notices.js"));
// subject.js reads Steam and the backend through Decky. Stand-ins for the three host modules only.
const steamHost = { router: { MainRunningApp: null }, store: { MainRunningApp: null }, calls: [], settings: { read_only: false } };
const hostModules = {
  "@decky/ui": { Router: steamHost.router },
  "@decky/api": {
    callable: (method) => async (...args) => {
      steamHost.calls.push([method, ...args]);
      return method === "get_plugin_settings" ? steamHost.settings : {};
    },
    useQuickAccessVisible: () => true,
  },
  react: {},
};
const Module = require("node:module");
const loadModule = Module._load;
Module._load = function (request, ...rest) {
  return Object.hasOwn(hostModules, request) ? hostModules[request] : loadModule.call(this, request, ...rest);
};
globalThis.window = { SteamUIStore: steamHost.store };
const subjectModule = require(join(out, "subject.js"));
const { detectRunning, observe, restore, choose, subject, idle: nobody } = subjectModule;
const { operations } = require(join(out, "ops.js"));
const settle = () => new Promise((resolve) => setImmediate(resolve));

function steamRuns(router, store = null) {
  steamHost.router.MainRunningApp = router && { appid: String(router), display_name: `Game ${router}` };
  steamHost.store.MainRunningApp = store && { appid: store };
}

async function freshSubject(saved) {
  subjectModule.resetSubject();
  steamRuns(null);
  steamHost.calls.length = 0;
  steamHost.settings = { read_only: false, ...(saved ? { last_played: saved } : {}) };
  subjectModule.followRunning();
  await settle();
}

test("the running game comes from the router, then Steam's UI store, then lifetime events", () => {
  const announced = new Set([3]);
  assert.equal(detectRunning({ appid: "1" }, { appid: 2 }, announced), 1);
  assert.equal(detectRunning({ appid: "0" }, { appid: "2" }, announced), 2);
  assert.equal(detectRunning(null, { appid: 2 ** 32 }, announced), 3);
  assert.equal(detectRunning(undefined, undefined, new Set()), null);
  subjectModule.resetSubject();
  steamRuns(null, 1182900);
  assert.equal(subjectModule.runningAppId(), 1182900);
  subjectModule.noteLifetime(1593500, true);
  steamRuns(null);
  assert.equal(subjectModule.runningAppId(), 1593500);
  assert.equal(subjectModule.runningTitle(1593500, [{ appid: 1593500, name: "God of War" }]), "God of War");
  subjectModule.noteLifetime(1593500, false);
  assert.equal(subjectModule.runningAppId(), null);
  assert.equal(subjectModule.runningTitle(1593500), null);
  steamRuns(1091500, 1593500);
  assert.equal(subjectModule.runningAppId(), 1091500);
  assert.equal(subjectModule.runningTitle(), "Game 1091500");
});

test("rules: running, a manual choice until the next start, the last game seen, then none", () => {
  assert.deepEqual(subject(nobody), { appId: null, badge: null });
  const playing = observe(nobody, 1);
  assert.deepEqual(subject(playing), { appId: 1, badge: "running" });
  const picked = choose(playing, 2);
  assert.deepEqual(subject(picked), { appId: 2, badge: "selected" });
  assert.deepEqual(subject(observe(picked, 1)), { appId: 2, badge: "selected" }, "a re-read of the same game keeps it");
  assert.deepEqual(subject(observe(picked, 1, true)), { appId: 1, badge: "running" }, "a start event ends it");
  assert.deepEqual(subject(observe(picked, 3)), { appId: 3, badge: "running" }, "so does a start seen only on reopen");
  assert.deepEqual(subject(choose(playing, 1)), { appId: 1, badge: "running" });
  assert.deepEqual(subject(choose(picked, null)), { appId: 1, badge: "running" });
  const exited = observe(playing, null);
  assert.deepEqual(subject(exited), { appId: 1, badge: "last" });
  assert.deepEqual(subject(choose(exited, 4)), { appId: 4, badge: "selected" });
  assert.deepEqual(subject(restore(nobody, 5)), { appId: 5, badge: "last" });
  assert.deepEqual(subject(restore(exited, 5)), { appId: 1, badge: "last" }, "this session's game wins");
  for (const bad of [undefined, 0, -1, 2 ** 32, "x", 1.5]) assert.deepEqual(restore(nobody, bad), nobody);
});

test("first run: no subject until a game runs, then it is recorded once", async () => {
  await freshSubject();
  assert.deepEqual(subjectModule.currentSubject(), { appId: null, badge: null });
  assert.deepEqual(steamHost.calls, [["get_plugin_settings"]]);
  steamRuns(1091500);
  subjectModule.followRunning(true);
  subjectModule.followRunning();
  await settle();
  assert.deepEqual(subjectModule.currentSubject(), { appId: 1091500, badge: "running" });
  assert.deepEqual(steamHost.calls.slice(1), [["set_last_played", 1091500]]);
  steamRuns(null);
  subjectModule.followRunning();
  assert.deepEqual(subjectModule.currentSubject(), { appId: 1091500, badge: "last" });
});

test("after a Decky restart the saved last game is the subject until a game runs", async () => {
  await freshSubject(1182900);
  assert.deepEqual(subjectModule.currentSubject(), { appId: 1182900, badge: "last" });
  assert.equal(subjectModule.currentGame(), 1182900);
  subjectModule.followRunning();
  await settle();
  assert.equal(steamHost.calls.filter(([m]) => m === "set_last_played").length, 0, "nothing new to record");
  steamRuns(1593500);
  subjectModule.followRunning(true);
  assert.deepEqual(subjectModule.currentSubject(), { appId: 1593500, badge: "running" });
});

test("a manual choice ends at the next start, also one missed while the panel was closed", async () => {
  await freshSubject(1182900);
  assert.equal(subjectModule.chooseGame(1593500), true);
  assert.deepEqual(subjectModule.currentSubject(), { appId: 1593500, badge: "selected" });
  steamRuns(1091500);
  subjectModule.followRunning(true); // the lifetime event
  assert.deepEqual(subjectModule.currentSubject(), { appId: 1091500, badge: "running" });

  subjectModule.chooseGame(1593500);
  subjectModule.followRunning(); // the delayed re-read and Quick Access opening keep it
  assert.deepEqual(subjectModule.currentSubject(), { appId: 1593500, badge: "selected" });
  steamRuns(2124490); // a game switch without an event reaching the plugin
  subjectModule.followRunning();
  assert.deepEqual(subjectModule.currentSubject(), { appId: 2124490, badge: "running" });

  subjectModule.chooseGame(null);
  steamRuns(null);
  subjectModule.followRunning();
  subjectModule.chooseGame(1593500);
  steamRuns(1091500);
  subjectModule.followRunning(); // nothing was running at the choice: a running game now is a new start
  assert.deepEqual(subjectModule.currentSubject(), { appId: 1091500, badge: "running" });
});

test("Steam's recent games: the latest time played among the installed games", () => {
  const times = { 1: 100, 2: 300, 3: 0, 4: undefined };
  const overview = (id) => (id === 5 ? null : id === 6 ? (() => { throw new Error("gone"); })() : { rt_last_time_played: times[id] });
  assert.equal(subjectModule.steamLastPlayed([1, 2, 3, 4, 5, 6], overview), 2);
  assert.equal(subjectModule.steamLastPlayed([3, 4, 5], overview), null, "never played");
  assert.equal(subjectModule.steamLastPlayed([1, 2], undefined), null, "no appStore");
  assert.equal(subjectModule.steamLastPlayed([], overview), null);
});

test("without the plugin's record the last game comes from Steam; the record and a running game come first", async () => {
  const library = [{ appid: 750920, name: "Shadow of the Tomb Raider" }, { appid: 367520, name: "Hollow Knight" }];
  const played = { 750920: 1798026000, 367520: 1797000000 };
  globalThis.window.appStore = { GetAppOverviewByAppID: (id) => ({ appid: id, rt_last_time_played: played[id] ?? 0 }) };
  try {
    await freshSubject();
    subjectModule.followSteamHistory([]);   // the library is still loading
    assert.deepEqual(subjectModule.currentSubject(), { appId: null, badge: null });
    subjectModule.followSteamHistory(library);
    assert.deepEqual(subjectModule.currentSubject(), { appId: 750920, badge: "last" });
    assert.ok(!steamHost.calls.some(([m]) => m === "set_last_played"), "Steam's history is not the plugin's record");

    await freshSubject(1182900);
    subjectModule.followSteamHistory(library);
    assert.deepEqual(subjectModule.currentSubject(), { appId: 1182900, badge: "last" });

    await freshSubject();
    steamRuns(1091500);
    subjectModule.followRunning(true);
    steamRuns(null);
    subjectModule.followRunning();
    subjectModule.followSteamHistory(library);
    assert.deepEqual(subjectModule.currentSubject(), { appId: 1091500, badge: "last" }, "seen in this session");

    played[750920] = played[367520] = 0;   // a new Steam account: first run stays first run
    await freshSubject();
    subjectModule.followSteamHistory(library);
    assert.deepEqual(subjectModule.currentSubject(), { appId: null, badge: null });
  } finally {
    delete globalThis.window.appStore;
  }
  await freshSubject();
  subjectModule.followSteamHistory(library);   // no appStore at all
  assert.deepEqual(subjectModule.currentSubject(), { appId: null, badge: null });
});

test("the subject stays put while an action runs, and a new subject drops the old result", async () => {
  await freshSubject(1182900);
  let release;
  const work = operations.act("Saving…", () => new Promise((resolve) => { release = resolve; }));
  assert.equal(subjectModule.chooseGame(1593500), false);
  release("Saved.");
  await work;
  assert.equal(operations.snapshot().status, "Saved.");
  subjectModule.chooseGame(1593500);
  assert.equal(operations.snapshot().status, null);
});

const active = { config: { enabled: true }, active: true, check: { ok: true } };
const off = { config: { enabled: false }, active: false };
const playable = {
  appid: 1, found: true, name: "Game", has_dlss_fsr: true, settings: {}, support: { ok: true },
  proton_files: { igdext: "shim" }, prefix_files: { ready: true },
  injection: { selected: { exe: "game.exe" }, candidates: [{}], other: [] },
};

test("a single next step takes precedence over a Proton change or an unavailable download", () => {
  const r = { ...playable, proton_hides_intel: true };
  const restart = { ...active, restart_needed: true, active: false };
  assert.match(nextStep(r, off, null, false).text, /Switch on XMX for every game/);
  assert.match(injectionBlock(r, off), /Switch on XMX/);
  assert.equal(nextStep(r, restart, null, false).action, "restart");
  assert.deepEqual(nextStep(r, restart, "Other", false), { text: "Close Other first." });
  assert.equal(nextStep({ ...r, pending_options: { kind: "on" } }, restart, null, false).action, "pending");
  assert.equal(nextStep(r, active, null, false).action, "experimental");
  assert.equal(nextStep({ ...r, running: true }, active, "Game", false).text, "Close Game first.");
  assert.match(nextStep(r, active, null, true).text, /Read-only/);
  assert.match(nextStep({ ...r, files: { anticheat: [{}] } }, active, null, false).text, /protected/);
  assert.match(injectionBlock({ ...r, settings: { fg: 3 } }, active), /Turn off frame generation/);
  assert.match(injectionBlock({ ...r, route: "manual" }, active), /launch options/);
  assert.match(injectionBlock({ ...r, injection: { ...r.injection, other: ["dxgi.dll"] } }, active), /Another tool/);
});

test("the game determines the menu hint and a previous XMX self-test alone cannot prove injection", () => {
  const native = { ...playable, has_xess: true };
  assert.match(nextStep(native, active, null, false).text, /not verified yet.*start the game once/i);
  assert.match(nextStep({ ...native, xess_needs_dx12: true }, active, null, false).text, /DirectX 12/);
  assert.match(nextStep(playable, active, null, false).text, /Switch on XeSS in place/);
  const injected = { ...playable, settings: { inject: true }, route: "plugin", last_run: { status: "xmx" } };
  assert.match(nextStep(injected, active, null, false).text, /Choose DLSS or FSR/);
  const summary = { state: "active", text: "XeSS ran on Intel's XMX units in the last run." };
  assert.deepEqual(nextStep({ ...injected, summary }, active, null, false), summary);
  assert.match(nextStep({ ...injected, summary, last_run: { status: "not_used" } }, active, null, false).text, /Choose DLSS or FSR/);
  assert.match(nextStep({ ...injected, summary, last_run: { status: "dlss_hidden" } }, active, null, false).text, /spoofing/);
  assert.deepEqual(nextStep({ ...native, summary, xess_needs_dx12: true }, active, null, false), summary);
});

test("a run on OptiScaler's FSR in place of XeSS heads Quick Access with the failure and the step", () => {
  const summary = { state: "failed", text: "Switch XeSS in place of DLSS/FSR off and on to reinstall." };
  const r = { ...playable, settings: { inject: true }, route: "plugin", summary, card: { state: "failed", chip: "FAILED" },
    last_run: { status: "fallback", fallback: { name: "fsr22", label: "FSR 2.2", reason: "bridge" } } };
  const step = nextStep(r, active, null, false);
  assert.deepEqual(step, summary);
  assert.deepEqual(headline(r, active, step), { title: "FSR 2.2 ran, not XeSS", state: "failed", chip: "FAILED",
    hint: summary.text });
  assert.equal(headline(r, active, nextStep(r, active, null, true)).title, "FSR 2.2 ran, not XeSS");
  assert.match(injectionBlock({ ...playable, injection: { ...playable.injection, other: ["libxess_dx11.dll"] } }, active),
    /its own libxess_dx11\.dll/);
});

test("an enforced refusal stays visible even in read-only mode; keep a usable recovery button", () => {
  const summary = { state: "blocked", text: "Won't start: XMX is off. Switch on XMX for every game." };
  const r = { ...playable, summary, launch_block: { action: "restart" } };
  assert.equal(nextStep(r, off, null, true).text, summary.text);
  assert.equal(nextStep(r, off, null, true).action, undefined);
  assert.equal(nextStep(r, off, null, false).action, "restart");
});

test("Steam notices fit a line, distinguish use from availability and suppress repeat successes", () => {
  const r = { expects: true, name: "God of War", status: "xmx", first_after_change: true, used: true };
  assert.equal(runNotice(r).body, "God of War: verified");
  assert.equal(runNotice({ ...r, used: false }).body, "God of War: XMX available");
  assert.equal(runNotice({ ...r, first_after_change: false }), null);
  assert.equal(runNotice({ ...r, expects: false }), null);
  const fsr22 = { name: "fsr22", label: "FSR 2.2", reason: "bridge" };
  for (const status of ["xmx", "refused", "unchanged", "not_used", "dlss_hidden", "compile_failed", "no_canary", "fallback"]) {
    const notice = runNotice({ ...r, status, name: "A very long game name ".repeat(4), fallback: fsr22 });
    assert.ok(notice.body.length <= 44 && notice.title.length <= 44, status);
  }
  assert.match(runNotice({ ...r, status: "not_used" }).body, /DLSS or FSR/);
  // OptiScaler's FSR 2.2 in place of XeSS: a failure, shown on every run
  const fallback = runNotice({ ...r, status: "fallback", used: false, first_after_change: false, fallback: fsr22 });
  assert.deepEqual(fallback, { title: "FSR 2.2 ran, not XeSS", body: "Switch XeSS in place of DLSS/FSR off and on.",
    critical: true, duration: 10000 });
  assert.equal(runNotice({ ...r, status: "fallback", fallback: { ...fsr22, reason: "init" } }).body,
    "XeSS didn't start. See the XeSS panel.");
  const check = { expects: true, problems: ["XMX is off.", "Secondary reason."] };
  assert.equal(launchNotice(check).title, "XMX unavailable");
  assert.equal(launchNotice({ ...check, refused: true }).body, "XMX is off.");
});

test("newer XeSS names the replacement DLL version or the reason the game keeps its own", () => {
  const r = { xess_latest: { allowed: true, version: "1.3.0" }, xess_target: "2.0.2.68", package: { xess_sdk: "v3.0.2" } };
  assert.equal(newerXeSS(r), "Automatic: XeSS 1.3.0 → 2.0.2.68 at launch");
  const reason = "Already the newest XeSS (2.0.2.68).";
  assert.equal(newerXeSS({ ...r, xess_latest: { allowed: false, reason } }), reason);
});

test("B owns the report, errors and loading flag even when A finishes last", async () => {
  const request = createRequest();
  const events = [];
  const a = Promise.withResolvers();
  const refresh = (read) => request.run(read, (x) => events.push(x), (e) => events.push(e), () => events.push("done"));
  const slow = refresh(() => a.promise);
  const failed = refresh(async () => { throw new Error("stale"); });
  await refresh(async () => "B");
  a.resolve("A");
  await Promise.all([slow, failed]);
  assert.deepEqual(events, ["B", "done"]);
});

test("a remount shares pending global status but a write starts a fresh read", async () => {
  const pending = [];
  const read = sharePending(() => {
    const task = Promise.withResolvers();
    pending.push(task);
    return task.promise;
  });
  const before = read(1);
  assert.equal(read(1), before);
  const after = read(2);
  pending[0].resolve("old");
  assert.equal(await before, "old");
  assert.equal(read(2), after);
  pending[1].reject(new Error("busy"));
  await assert.rejects(after, /busy/);
  const retry = read(2);
  pending[2].resolve("new");
  assert.equal(await retry, "new");
  assert.equal(pending.length, 3);
});

test("one Steam registration takes both fields, including empty defaults and synchronous callbacks", async () => {
  let registrations = 0, releases = 0;
  const fields = await readFields((receive) => {
    registrations++;
    receive({ strCompatToolName: "" });
    receive({ strLaunchOptions: "" });
    receive({ strLaunchOptions: "late" });
    return { unregister: () => releases++ };
  }, 3000, "both");
  assert.deepEqual(fields, { options: "", tool: "" });
  assert.equal(registrations, 1);
  assert.equal(releases, 1);
});

test("a Steam timeout preserves the field received, and single-field readback does not wait", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  let send, releases = 0;
  const register = (receive) => {
    send = receive;
    return { unregister: () => releases++ };
  };
  const both = readFields(register, 3000, "both");
  send({ strLaunchOptions: "-keep" });
  assert.equal(releases, 0);
  t.mock.timers.tick(3000);
  send({ strCompatToolName: "late" });
  assert.deepEqual(await both, { options: "-keep", tool: null });
  const tool = readFields(register, 3000, "tool");
  send({ strCompatToolName: "" });
  assert.equal(releases, 2);
  assert.equal((await tool).tool, "");
});

test("one busy state survives a remount and a selection change drops the old result", async () => {
  const ops = createOperations();
  const work = Promise.withResolvers();
  const first = ops.act("Main", () => work.promise);
  let other = false;
  await ops.act("Advanced", async () => { other = true; });
  assert.equal(other, false);
  assert.equal(ops.snapshot().busy, "Main");
  ops.clearStatus();
  work.resolve("from A");
  await first;
  assert.deepEqual(ops.snapshot(), { busy: null, status: null, revision: 1, progress: undefined, source: undefined });
  await ops.act("Advanced", async () => { throw new Error("failed"); });
  assert.equal(ops.snapshot().status, "failed");
  ops.clearStatus();
});

test("show the result in its Advanced section for one minute from the last action", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const ops = createOperations();
  await ops.act("Installing", async () => "Tools ready.", "tools");
  assert.equal(ops.snapshot().source, "tools");
  t.mock.timers.tick(45_000);
  await ops.act("Saving", async () => "Preference saved.", "game");
  t.mock.timers.tick(59_999);
  assert.equal(ops.snapshot().source, "game");
  assert.equal(ops.snapshot().status, "Preference saved.");
  t.mock.timers.tick(1);
  assert.equal(ops.snapshot().status, null);
  assert.equal(ops.snapshot().source, undefined);
  await ops.act("Saving", async () => "Read-only mode on.", "plugin");
  ops.clearStatus(); // game lifetime event while the panel is closed
  assert.equal(ops.snapshot().status, null);
});

const idle = () => null;
const yes = async () => true;
const game = { appid: 1, name: "A", folder: "/games/A" };
const unchanged = { options: "", changed: false };

function steam(options = "wrapped", tool = "experimental") {
  const writes = [];
  return {
    writes,
    readAppDetails: async () => ({ options, tool }),
    readLaunchOptions: async () => options,
    readCompatTool: async () => tool,
    writeLaunchOptions: async (id, value) => { writes.push([id, "options", value]); return options = value; },
    writeCompatTool: async (id, value) => { writes.push([id, "tool", value]); return tool = value; },
  };
}

test("a missing read-back cannot confirm removal to empty options", async () => {
  const flows = createFlows({}, { writeLaunchOptions: async () => null }, yes, idle);
  await assert.rejects(flows.writeAndConfirm(1, { options: "", changed: true }), /Steam did not answer; nothing confirmed/);
});

test("Forget checks both Steam edits before letting go of the record", async () => {
  const calls = [];
  const client = steam();
  const api = { forgetUninstalled: async (...args) => {
    calls.push(args);
    return { done: calls.length === 2, options_reset: "-user", compat_reset: "" };
  } };
  await createFlows(api, client, yes, idle).forget(game, false);
  assert.deepEqual(calls, [[1, false, "wrapped", "experimental"], [1, false, "-user", ""]]);
  assert.deepEqual(client.writes, [[1, "options", "-user"], [1, "tool", ""]]);
});

test("Forget preserves a different Proton chosen later", async () => {
  const client = steam("wrapped", "custom");
  const api = { forgetUninstalled: async (id, whole, options, tool) => {
    assert.equal(tool, "custom");
    return { done: options === "", options_reset: "", compat_reset: null };
  } };
  await createFlows(api, client, yes, idle).forget(game, false);
  assert.deepEqual(client.writes, [[1, "options", ""]]);
});

test("canceling whole-folder removal after seeing the path and size touches nothing", async () => {
  const api = { leftoverSize: async () => ({ folder: game.folder, folder_size: 123 }) };
  const cancel = async (_, body) => {
    assert.match(body, /\/games\/A/);
    assert.match(body, /123 bytes/);
    return false;
  };
  assert.equal(await createFlows(api, {}, cancel, idle).forget(game, true), null);
});

test("Retry skips an already confirmed edit and verifies a new one", async () => {
  const client = steam("user");
  const confirmed = [];
  const api = {
    retryPending: async (_, options) => ({ changed: options !== "wrapped user", options: "wrapped user" }),
    confirmOptions: async (...args) => { confirmed.push(args); return { ok: true }; },
  };
  const flows = createFlows(api, client, yes, idle);
  await flows.retry(1);
  await flows.retry(1);
  assert.deepEqual(client.writes, [[1, "options", "wrapped user"]]);
  assert.deepEqual(confirmed, [[1, "wrapped user"]]);
});

test("Undo turns the game's features off before removing its XMX source", async () => {
  const calls = [];
  const api = {
    setFrameGeneration: async (id, _, n) => { calls.push([id, n]); return unchanged; },
    setOverlay: async (id, _, on) => { calls.push([id, on]); return unchanged; },
    dependents: async (what) => { calls.push(what); return []; },
    disableGame: async (id) => { calls.push(id); return unchanged; },
  };
  await createFlows(api, steam(), yes, idle).undoPending({
    ...game, pending_options: { kind: "on" }, settings: { xmx: true, fg: 2, overlay: true },
  });
  assert.deepEqual(calls, [[1, 0], [1, false], "xmx:1", 1]);
});

test("restore keeps a manual Proton choice and asks before forgetting", async () => {
  const client = steam("", "custom");
  const forgotten = [];
  const api = { forgetCompatTool: async (id) => { forgotten.push(id); return {}; } };
  const compat = { previous: "", set: "experimental" };
  await createFlows(api, client, async () => false, idle).restoreProton(1, compat);
  assert.deepEqual(forgotten, []);
  await createFlows(api, client, yes, idle).restoreProton(1, compat);
  assert.deepEqual(forgotten, [1]);
  assert.deepEqual(client.writes, []);
});

test("global off asks once and stops on an unconfirmed Proton restore", async () => {
  const calls = [];
  const api = {
    dependents: async (what) => {
      assert.equal(what, "global");
      return [{ appid: 2, name: "Two", needs: ["fg", "fsr_xess"] }, { ...game, needs: ["inject"] }];
    },
    setFrameGeneration: async (id, _, n) => { calls.push([id, n]); return unchanged; },
    disableInject: async (...args) => { calls.push(args); return { ...unchanged, compat_restore: "" }; },
    forgetCompatTool: async () => { calls.push("forgot"); },
    globalDisable: async () => { calls.push("global off"); },
  };
  const client = { ...steam(), writeCompatTool: async () => "experimental" };
  const confirm = async (_, body) => { assert.match(body, /Two, A/); calls.push("confirm"); return true; };
  await assert.rejects(createFlows(api, client, confirm, idle).xmxOff(), /A: Steam did not confirm/);
  assert.deepEqual(calls, ["confirm", [2, 0], [1, "wrapped", false, "experimental"]]);
});

test("Remove everything passes only verified games and names those left", async () => {
  const confirmed = [];
  const api = {
    removeEverythingPlan: async (current) => {
      if (current) assert.deepEqual(current, { 1: { options: "wrapped" }, 2: { tool: "experimental" } });
      return { steps: [
        { step: "game", appid: 1, name: "One", updated: 31, needs_options: true, options_reset: "" },
        { step: "game", appid: 2, name: "Two", updated: 42, needs_tool: true, compat_reset: "" },
        { step: "remove_package" },
      ] };
    },
    removeEverythingFinish: async (games) => { confirmed.push(games); return { ok: false, left: [2] }; },
  };
  const client = { ...steam(), writeCompatTool: async () => null };
  const result = await createFlows(api, client, yes, idle).removeEverything();
  assert.deepEqual(confirmed, [{ 1: { updated: 31, options: "" } }]);
  assert.match(result, /Steam did not confirm: Two/);
});

test("restart and global changes recheck running games and show restart errors", async () => {
  let running = "Two";
  const api = {
    setupPackage: async () => { running = "One"; return {}; },
    restartGameMode: async () => ({ ok: false, error: "restart failed (exit 3)" }),
  };
  const flows = createFlows(api, {}, yes, () => running);
  await assert.rejects(flows.restart(), /Close Two first/);
  await assert.rejects(flows.xmxOff(), /Close Two first/);
  running = null;
  await assert.rejects(flows.restart(), /restart failed \(exit 3\)/);
  await assert.rejects(flows.globalOn({ package: {}, config: {}, choices: [{ supported: true }] }, 0), /Close One first/);
});

test("progress follows the operation across mounts and ignores unrelated or late events", async () => {
  const ops = createOperations();
  const work = Promise.withResolvers();
  const change = ops.act("Applying", () => work.promise, "global");
  const event = { op: "setup_package", stage: "XeSS SDK", done: 0, total: 0 };
  ops.progress(event);
  ops.progress({ ...event, op: "setup_tools" });
  assert.equal(ops.snapshot().progress, event);
  work.resolve("on");
  await change;
  ops.progress(event);
  assert.equal(ops.snapshot().progress, undefined);
  ops.clearStatus();
});

test("the first global confirmation precedes downloads, even when canceled", async () => {
  const calls = [];
  const g = { package: {}, config: {}, choices: [{ supported: true }] };
  let allowed = false;
  const flows = createFlows({
    setupPackage: async () => { calls.push("download"); return {}; },
    globalEnable: async () => { calls.push("enable"); return { ok: true }; },
  }, {}, async (_, message) => {
    assert.match(message, /34 MB.*35 MB.*77 MB.*shared Proton.*Remove everything.*Restart Game Mode/);
    calls.push("ask");
    return allowed;
  }, idle);
  await flows.globalOn(g, 0);
  allowed = true;
  await flows.globalOn(g, 0);
  await flows.globalOn({ ...g, package: { ready: true }, config: { pkg: "installed" } }, 0);
  assert.deepEqual(calls, ["ask", "ask", "download", "enable", "enable"]);
});

test("a changed selection after setup stops the game write", async () => {
  let selected = 1;
  const api = { checkInject: async () => ({}), setupTools: async () => { selected = 2; return {}; } };
  const flows = createFlows(api, steam(), yes, idle, () => {
    if (selected !== game.appid) throw new Error("selection changed");
  });
  const injection = { selected: { dir: "", exe: "game.exe" }, tools: {} };
  await assert.rejects(flows.injectOn({ ...game, injection }, false, false), /selection changed/);
});

test("check the exact game file before downloading and reconfigure without writing Steam settings", async () => {
  const client = steam();
  const calls = [];
  const api = {
    checkInject: async (_, options, opts) => { calls.push([options, opts]); return { error: "Conflict" }; },
    setupTools: async () => assert.fail("unexpected download"),
    reconfigureInject: async (_, opts) => { calls.push(opts); return {}; },
  };
  const flows = createFlows(api, client, yes, idle);
  const injection = { selected: { dir: "bin", exe: "game.exe", stamp: "10:1" }, tools: {} };
  const choice = { exe_dir: "bin", exe: "game.exe", stamp: "10:1" };
  await assert.rejects(flows.injectOn({ ...game, injection }, true, false), /Conflict/);
  await flows.reconfigure(1, choice, false, true);
  assert.deepEqual(calls, [
    ["wrapped", { ...choice, optipatcher: true, spoof: false, compat_tool: "experimental" }],
    { ...choice, optipatcher: false, spoof: true, compat_tool: "experimental", launch_options: "wrapped" },
  ]);
  assert.deepEqual(client.writes, []);
});

test("per-game XMX uses the tool Steam currently has selected", async () => {
  const calls = [];
  const api = { enableGame: async (...args) => { calls.push(args); return unchanged; } };
  await createFlows(api, steam("wrapped", "custom"), yes, idle).gameOn(game, true);
  assert.deepEqual(calls, [[1, "wrapped", { xess_latest: true }, false, "custom"]]);
});

test("injection reads both fields together again after download and refuses a partial answer", async () => {
  const reads = [{ options: "user", tool: "custom" }, { options: "new", tool: null }];
  const client = { readAppDetails: async () => reads.shift() };
  const api = {
    checkInject: async (_, options, opts) => {
      assert.equal(options, "user");
      assert.equal(opts.compat_tool, "custom");
      return {};
    },
    setupTools: async () => ({}),
    enableInject: async () => assert.fail("unverified Proton"),
  };
  const flows = createFlows(api, client, yes, idle);
  const injection = { selected: { dir: "", exe: "game.exe" }, tools: {} };
  await assert.rejects(flows.injectOn({ ...game, injection }, false, false), /Steam did not answer/);
  assert.equal(reads.length, 0);
});

test("restoring Steam's default confirms the empty tool before forgetting", async () => {
  const client = steam();
  const api = { forgetCompatTool: async (id) => {
    assert.equal(await client.readCompatTool(id), "");
    return {};
  } };
  const result = await createFlows(api, client, yes, idle).restoreProton(1,
    { previous: "", previous_name: "Steam's default", set: "experimental" });
  assert.equal(result, "Restored Steam's default.");
  assert.deepEqual(client.writes, [[1, "tool", ""]]);
});

test("overlay results confirm the new setting in a few words", async () => {
  const flows = createFlows({ setOverlay: async () => unchanged }, steam(), yes, idle);
  assert.equal(await flows.overlay(1, true), "Overlay enabled.");
  assert.equal(await flows.overlay(1, false), "Overlay disabled.");
});

test("global result includes the failed step and Proton notes", async () => {
  const api = {
    dependents: async () => [],
    globalDisable: async () => ({
      ok: false, restart_needed: true, shim: { notes: ["Proton changed"] },
      steps: [{ step: "reload", ok: true, detail: "ok" }, { step: "stop", ok: false, detail: "timeout" }],
    }),
  };
  const result = await createFlows(api, {}, yes, idle).xmxOff();
  assert.match(result, /stop: timeout/);
  assert.match(result, /Proton changed/);
  assert.match(result, /Restart Game Mode/);
  assert.doesNotMatch(result, /reload/);
});
