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
const { nextStep, injectionBlock, newerXeSS, headline, clock, formatTimes, legacyCard, legacyOverview, legacyReport } =
  require(join(out, "panel.js"));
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

test("injection blocks name the first reason the replacement can't be switched on", () => {
  const r = { ...playable, proton_hides_intel: true };
  assert.match(injectionBlock(r, off), /Switch on XMX/);
  assert.match(injectionBlock({ ...r, settings: { fg: 3 } }, active), /Turn off frame generation/);
  assert.match(injectionBlock({ ...r, route: "manual" }, active), /launch options/);
  assert.match(injectionBlock({ ...r, injection: { ...r.injection, other: ["dxgi.dll"] } }, active), /Another tool/);
  assert.match(injectionBlock({ ...playable, injection: { ...playable.injection, other: ["libxess_dx11.dll"] } }, active),
    /its own libxess_dx11\.dll/);
});

// Alone in the Dark, 2026-12-28: the run 17:19-17:23, the GPU hang at 17:22:13, FSR 2.2 in DirectX 11
const at = (h, m, s = 0) => new Date(2026, 11, 28, h, m, s).getTime() / 1000;
const today = new Date(2026, 11, 28, 18, 0);
const hangRun = { status: "fallback", text: "OptiScaler used FSR 2.2, not XeSS (DirectX 11 without the bridge)",
  start: at(17, 19), end: at(17, 23), time: at(17, 23, 5), driver: { id: "system", mesa: "26.3.2" },
  planned_api: "dx12", api: "dx11", gpu_check: "matched", gpu_hang: { time: at(17, 22, 13), lines: [] },
  fallback: { name: "fsr22", label: "FSR 2.2", reason: "bridge" }, used: false, start_text: "2026-12-28 17:19:00",
  canary_text: null, hook_log: null, hook_last: null, journal: [] };
const aitdRows = [
  { id: "driver", state: "pass", text: "System 26.3.2 · Set in Steam · XMX supported.", detail: null, action: null },
  { id: "xmx", state: "pass", text: "Active in Game Mode.", detail: null, action: null },
  { id: "proton", state: "pass", text: "Proton Experimental is ready for XMX.", detail: null, action: null },
  { id: "upscaler", state: "fail", text: "The DirectX 11 bridge is missing from this game.", detail: null,
    action: "repair_replacement" },
  { id: "run", state: "fail", text: "The driver hung the GPU at {hangTime} (Mesa 26.3.2).",
    detail: "OptiScaler used FSR 2.2, not XeSS.\nGame ran in DX11; setup was DX12 only.", action: "use_main" },
];
const aitd = { ...playable, appid: 1310410, name: "Alone in the Dark", launch_options: null, checked_at: at(17, 28),
  running_since: null, checklist: aitdRows, last_run: hangRun, pending_options: null,
  card: { appid: 1310410, primary: "run", state: "fail", compact: "GPU hang {hangTime} · Mesa 26.3.2",
    inputs: { xess: null, dlss: true, fsr: "2.2", fg: null } } };

test("times: today's clock, an earlier day with its date, a missing time with its separator", () => {
  assert.equal(clock(at(17, 22, 13), today), "17:22");
  assert.equal(clock(at(17, 22) - 86400, today), "27 Dec 17:22");
  assert.equal(clock(new Date(2025, 11, 27, 17, 22).getTime() / 1000, today), "27 Dec 2025 17:22");
  assert.equal(formatTimes("GPU hang {hangTime} · Mesa 26.3.2", hangRun, today), "GPU hang 17:22 · Mesa 26.3.2");
  assert.equal(formatTimes("XeSS ran on XMX · {endTime}", { end: null }, today), "XeSS ran on XMX");
  assert.equal(formatTimes("The GPU hung at {hangTime}.", null, today), "The GPU hung.");
});

test("the views' report comes from the checklist: the leading check, its compact line and its action", () => {
  const r = legacyReport(aitd);
  assert.equal(r.launch_options, "");                              // Steam didn't answer: never parsed as ""
  assert.equal(r.card.state, "failed");
  assert.match(r.card.path, /^GPU hang \d\d:\d\d · Mesa 26\.3\.2$/);
  assert.deepEqual(r.card.facts, []);
  assert.equal(r.summary.state, "failed");
  assert.match(r.summary.text, /^The driver hung the GPU at \d\d:\d\d \(Mesa 26\.3\.2\)\.$/);
  assert.equal(r.last_run.used, false);
  const step = nextStep(r, active, null, false);
  assert.equal(step.text, r.summary.text);
  assert.equal(step.action, undefined);                            // Use Mesa main has no button in these views
  const h = headline(r, active, step);
  assert.deepEqual([h.title, h.state, h.chip, h.hint], [r.summary.text, "failed", "FAILED", undefined]);
  // the three fixes the current panel has buttons for, locked while the game runs or in read-only mode
  const lead = (id, state, action) => legacyReport({ ...aitd, card: { ...aitd.card, primary: id, state },
    checklist: aitdRows.map((row) => row.id === id ? { ...row, state, action } : row) });
  assert.equal(nextStep(lead("upscaler", "fail", "retry_options"), active, null, false).action, "pending");
  assert.equal(nextStep(lead("xmx", "pending", "restart"), active, null, false).action, "restart");
  assert.equal(nextStep(lead("xmx", "pending", "restart"), active, "Other", false).action, undefined);
  assert.equal(nextStep(lead("proton", "fail", "experimental"), active, null, false).action, "experimental");
  assert.equal(nextStep(lead("proton", "fail", "experimental"), active, null, true).action, undefined);
  assert.equal(nextStep({ ...lead("proton", "fail", "experimental"), running: true }, active, null, false).action,
    undefined);
  const pass = lead("run", "pass", null);
  assert.equal(nextStep(pass, active, null, false).state, "active");
  assert.equal(pass.card.state, "verified");
  assert.equal(lead("upscaler", "neutral", null).card.state, "off");
  // no game, or a game Steam can't find
  assert.match(nextStep(null, { ...active, restart_needed: true }, null, false).text, /Restart Game Mode/);
  assert.equal(nextStep(null, { ...active, restart_needed: true }, null, false).action, "restart");
  assert.equal(nextStep(legacyReport({ appid: 2, found: false, error: "library offline" }), active, null, false).text,
    "library offline");
});

test("library cards: Tiles mapped for the current Games view, errors passed through", () => {
  const tile = { appid: 7, primary: "upscaler", state: "neutral", compact: "No XeSS, DLSS or FSR",
    inputs: { xess: null, dlss: false, fsr: false, fg: null } };
  assert.deepEqual(legacyCard(tile), { appid: 7, state: "none", chip: "NO XESS PATH", path: "No XeSS, DLSS or FSR",
    facts: [], inputs: tile.inputs });
  assert.deepEqual(legacyCard({ appid: 7, error: "not installed" }), { appid: 7, error: "not installed" });
  const hang = { ...tile, primary: "run", state: "fail", compact: "GPU hang {hangTime} · Mesa 26.3.2",
    times: { hangTime: at(17, 22, 13) } };
  assert.match(legacyCard(hang).path, /^GPU hang \d\d:\d\d · Mesa 26\.3\.2$/);
  assert.equal(formatTimes(hang.compact, hang.times, today), "GPU hang 17:22 · Mesa 26.3.2");
  const [entry] = legacyOverview([{ appid: 7, card: tile }]);
  assert.equal(entry.card.chip, "NO XESS PATH");
  assert.deepEqual(legacyOverview({ error: "x" }), { error: "x" });
});

test("Steam notices: the backend's text, times local, one per run", () => {
  const reply = { ...hangRun, appid: 1310410, name: "Alone in the Dark", expects: true, first_after_change: false,
    offer_main: true, notice: { title: "GPU hang at {hangTime} · Mesa 26.3.2", body: "Try Mesa main for this game.",
      critical: true } };
  assert.deepEqual(runNotice(reply, today), { title: "GPU hang at 17:22 · Mesa 26.3.2",
    body: "Try Mesa main for this game.", critical: true, duration: 10000 });
  const fsr = { ...reply, gpu_hang: null, gpu_check: "clear",
    notice: { title: "FSR 2.2 ran, not XeSS", body: "DX11 bridge missing. Repair replacement.", critical: true } };
  assert.equal(runNotice(fsr, today).title, "FSR 2.2 ran, not XeSS");
  const ok = { ...reply, notice: { title: "XMX available", body: "XeSS use wasn't confirmed.", critical: false } };
  assert.deepEqual(runNotice(ok, today), { title: "XMX available", body: "XeSS use wasn't confirmed.", critical: false });
  assert.equal(runNotice({ ...reply, notice: null }), null);
  assert.equal(runNotice({ ...reply, stale: true }), null);
  assert.equal(runNotice({ error: "Steam folder not found" }), null);
  for (const n of [reply, fsr, ok]) {
    const shown = runNotice(n, today);
    assert.ok(shown.title.length <= 45 && shown.body.length <= 45);
  }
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

test("Remove changes for this game: its Steam restore with read-back, then only its own changes", async () => {
  const calls = [];
  const api = {
    removeEverythingPlan: async (current, only) => {
      calls.push(["plan", current, only]);
      return { steps: [{ step: "game", appid: 7, name: "Seven", updated: 5, needs_options: true, needs_tool: true,
        options_reset: "", compat_reset: "" }] };
    },
    removeEverythingFinish: async (confirmed, only) => {
      calls.push(["finish", confirmed, only]);
      return { ok: true, left: [], kept: ["kept /g/dxgi.dll (changed since)"] };
    },
  };
  const client = steam();
  const result = await createFlows(api, client, yes, idle).removeGameChanges(7, "Seven");
  assert.deepEqual(calls, [
    ["plan", undefined, 7],
    ["plan", { 7: { options: "wrapped", tool: "experimental" } }, 7],
    ["finish", { 7: { updated: 5, options: "", tool: "" } }, 7],
  ]);
  assert.equal(result, "Seven: the plugin's changes are removed.\nkept /g/dxgi.dll (changed since)");
  // a game that runs: nothing asked, nothing written
  await assert.rejects(createFlows(api, steam(), yes, (id) => (id === 7 ? "Seven" : null)).removeGameChanges(7, "Seven"),
    /Close Seven first/);
  assert.equal(calls.length, 3);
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
    assert.match(message, /26 MB.*35 MB.*77 MB.*shared Proton.*Remove everything.*Restart Game Mode/);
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
