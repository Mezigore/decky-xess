// The preview's situations. Each one is fixture data only (tools/preview/fixtures.json, written by fixtures.py
// with the plugin's own Python code): what Steam runs, the last game the backend remembers, the session's XMX state
// and the report of each game. Nothing here depends on how the views are built.
import fixtures from './fixtures.json';

export type GlobalKey = keyof typeof fixtures.global;
export type ReportKey = keyof typeof fixtures.reports;

export interface Scenario {
  title: string;
  /** Router.MainRunningApp and SteamUIStore.MainRunningApp when the preview opens */
  running: number | null;
  /** settings.json's last_played */
  lastPlayed?: number;
  global: GlobalKey;
  /** the report game_report answers per game; other games get their own fixture or "not installed" */
  reports: Record<number, ReportKey>;
  readOnly?: boolean;
  /** setup_package downloads slowly and reports progress until the preview ends */
  download?: boolean;
  /** appStore.GetAppOverviewByAppID(id).rt_last_time_played (Steam's "Recent Games"); 0 for every other game */
  steamPlayed?: Record<number, number>;
}

export const CYBERPUNK = 1091500, PLAGUE_TALE = 1182900, GOD_OF_WAR = 1593500, SILENT_HILL_2 = 2124490,
  HOLLOW_KNIGHT = 367520, HUNT = 594650, SHADOW_OF_THE_TOMB_RAIDER = 750920, ALONE_IN_THE_DARK = 1310410;

export const scenarios: Record<string, Scenario> = {
  s1: { title: 'First run: no game seen, XMX off, nothing downloaded', running: null, global: 'none', reports: {} },
  s2: { title: 'Cyberpunk 2077 running, own XeSS 2.0.1 → 2.0.2, verified', running: CYBERPUNK, global: 'active',
    reports: { [CYBERPUNK]: 'cyberpunk-verified' } },
  s3: { title: "A Plague Tale: Requiem, XeSS in place of DLSS/FSR, XMX off: won't start", running: null,
    lastPlayed: PLAGUE_TALE, global: 'off', reports: { [PLAGUE_TALE]: 'plague-inject-off' } },
  s4: { title: 'God of War, XeSS in place of DLSS/FSR, verified, Proton 11.0 → Experimental', running: GOD_OF_WAR,
    global: 'active', reports: { [GOD_OF_WAR]: 'gow-verified' } },
  s5: { title: 'Restart Game Mode after switching on XMX for every game', running: null, lastPlayed: CYBERPUNK,
    global: 'restart', reports: { [CYBERPUNK]: 'cyberpunk-restart' } },
  s6: { title: 'Downloading xess-xmx-linux', running: null, lastPlayed: CYBERPUNK, global: 'none',
    reports: { [CYBERPUNK]: 'cyberpunk-first' }, download: true },
  s7: { title: 'SILENT HILL 2 running, frame generation 2× through FSR', running: SILENT_HILL_2, global: 'active',
    reports: { [SILENT_HILL_2]: 'sh2-fg' } },
  s8: { title: 'Hollow Knight running: no XeSS, DLSS or FSR', running: HOLLOW_KNIGHT, global: 'active',
    reports: { [HOLLOW_KNIGHT]: 'hollow-knight' } },
  s9: { title: 'Hunt: Showdown 1896 running: EasyAntiCheat', running: HUNT, global: 'active',
    reports: { [HUNT]: 'hunt-eac' } },
  s10: { title: 'God of War chosen by hand, then Cyberpunk 2077 starts', running: null, lastPlayed: PLAGUE_TALE,
    global: 'active', reports: { [PLAGUE_TALE]: 'plague-inject-active', [GOD_OF_WAR]: 'gow-verified',
      [CYBERPUNK]: 'cyberpunk-verified' } },
  s11: { title: "No last game in the plugin's settings (an older build): Steam's most recently played game",
    running: null, global: 'active', reports: { [SHADOW_OF_THE_TOMB_RAIDER]: 'sotr-verified' },
    // 2026-12-23 12:50 and a day earlier, in seconds like Steam's
    steamPlayed: { [SHADOW_OF_THE_TOMB_RAIDER]: 1798026600, [HOLLOW_KNIGHT]: 1797940200 } },
  s12: { title: 'Alone in the Dark: GPU hang on System 26.3.2 at 17:22, and FSR 2.2 in place of XeSS (DX11, no bridge)',
    running: null,
    lastPlayed: ALONE_IN_THE_DARK, global: 'active', reports: { [ALONE_IN_THE_DARK]: 'alone-fallback' } },
};

/** A game without a report in the scenario: its fixture with the same session, else "not installed". */
export function reportFor(s: Scenario, appid: number) {
  const key = s.reports[appid] ?? (Object.keys(fixtures.reports) as ReportKey[])
    .find(k => fixtures.reports[k].appid === appid && fixtures.reports[k].global?.active === fixtures.global[s.global].active);
  if (!key) return { appid, found: false, launch_options: '', error: 'not installed in a Steam library' };
  return structuredClone(fixtures.reports[key]) as Record<string, any>;
}

export { fixtures };
