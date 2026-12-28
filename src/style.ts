// Adapted from decky-atlas8 (BSD-3-Clause, see LICENSE).
// Copyright (c) 2026, David Melikidze; Original Copyright (c) 2022-2024, Steam Deck Homebrew.
import { gamepadDialogClasses } from "@decky/ui";

export const css = `
.xs { --accent:#75cbff; --muted:#b5bfcd; --panel:#202731; --control:#343e4c;
  font-size:14px; line-height:1.3; color:#f3f5f8; font-variant-numeric:tabular-nums; overflow-wrap:anywhere }
.xs.xs-panel { padding:5px 10px 10px }
.xs .xs-row, .xs .xs-line { display:flex; align-items:center; gap:6px; min-width:0 }
.xs .xs-row { width:100%; align-items:stretch }
.xs .xs-line { justify-content:space-between }
.xs .xs-stack { display:flex; flex-direction:column; gap:6px; min-width:0 }
.xs .xs-btn { font-family:inherit!important; font-size:13px!important; font-weight:600!important; line-height:1.25!important;
  display:flex!important; align-items:center; justify-content:center; width:100%!important; min-width:0!important;
  min-height:32px; height:auto!important; padding:6px 3px!important; border-radius:6px!important; border:0!important;
  margin:0!important; color:#edf2f8!important; background:var(--control)!important; box-shadow:none!important;
  text-transform:none!important; white-space:normal!important; letter-spacing:normal!important; box-sizing:border-box; transition:none!important }
.xs .xs-row .xs-btn { flex:1 1 0!important }
.xs .xs-btn.xs-selected { background:#225076!important; color:white!important; box-shadow:inset 0 -2px var(--accent)!important }
.xs .xs-btn.xs-danger { background:#532d31!important; color:#ffccc1!important }
.xs .xs-btn:hover:not(:disabled) { filter:brightness(1.2) }
.xs .xs-btn:focus, .xs .xs-btn.gpfocus { outline:2px solid white!important; outline-offset:1px }
.xs .xs-btn:disabled, .xs .xs-btn.Disabled { opacity:.72 }
.xs .xs-btn::before { display:none!important }
.xs .xs-label, .xs .xs-badge { color:var(--muted); font-weight:650; font-size:11px; letter-spacing:.08em; text-transform:uppercase }
.xs .xs-label { margin:13px 0 3px }
.xs .xs-muted { font-size:12px; line-height:1.4; color:var(--muted) }
.xs .xs-mark { font-size:17px; font-weight:700; line-height:1; flex:none; vertical-align:middle }
.xs .xs-pass { color:#79e5b8 }
.xs .xs-fail { color:#ff9d99 }
.xs .xs-neutral { color:var(--muted) }
.xs .xs-pending { color:var(--accent) }
.xs .xs-badge { flex:none; font-size:10px; letter-spacing:.05em }
.xs .xs-game { font-size:15px; font-weight:600; padding:0 2px 8px }
.xs .xs-check-link { background:#151d27!important; padding:10px 11px!important; flex-direction:column; align-items:stretch;
  gap:10px; text-align:left; font-size:14px!important }
.xs .xs-check-link .xs-line { color:var(--accent); font-size:13px; border-top:1px solid #ffffff20; padding-top:7px }
.xs .xs-marks { display:grid; grid-template-columns:repeat(5,minmax(0,1fr)); font-size:11px; color:var(--muted); text-align:center }
.xs .xs-marks .xs-mark { font-size:19px; display:block; margin-bottom:4px }
.xs .xs-summary { gap:8px; text-align:left; justify-content:space-between; padding-inline:10px!important }
.xs .xs-summary > span:last-child { color:var(--accent) }
.xs.xs-panel .xs-summary { padding-inline:8px!important }
.xs.xs-panel .xs-notice { margin:7px 0 0 }
.xs .xs-short { width:auto!important; padding-inline:12px!important; max-width:100%; flex:none }
.xs .xs-strip { margin-top:7px; padding:7px 10px; border-radius:6px; font-size:12px; background:#1a3246; white-space:pre-wrap }
.xs .xs-track { height:4px; margin-top:6px; border-radius:3px; background:#ffffff26 }
.xs .xs-track div { height:100%; background:var(--accent); border-radius:inherit }
.xs .xs-feature { padding:6px 0; text-wrap:balance }
.xs .xs-nav { padding-top:11px; margin-top:12px; border-top:1px solid #ffffff20 }

.xs.xs-full { background:#131922; height:100vh; box-sizing:border-box; padding:40px 0 42px }
.xs .xs-page { min-height:100%; display:flex; flex-direction:column; max-width:1180px; margin:0 auto }
.xs .xs-heading { display:flex; align-items:center; gap:14px; padding:14px 24px 10px }
.xs .xs-heading h1 { font-size:18px; font-weight:650; margin:0; line-height:1.2; min-width:0 }
.xs .xs-heading small { font-size:13px; color:var(--accent); letter-spacing:.08em; vertical-align:1px }
.xs .xs-tabs { width:480px; flex:none; margin-left:auto }
.xs .xs-heading .xs-done { width:80px!important; flex:none }
.xs .xs-scroll { height:100%; overflow-y:auto }
.xs .xs-body { padding:4px 24px 14px }
.xs .xs-columns { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:12px }
.xs .xs-card { display:flex; flex-direction:column; gap:8px; padding:14px 16px; min-width:0; background:var(--panel); border-radius:9px }
.xs .xs-card .xs-label { margin:0 0 2px; padding-bottom:9px; color:var(--accent); border-bottom:1px solid #ffffff20 }
.xs .xs-page .xs-strip { margin:0 24px 6px; position:sticky; top:0; z-index:2 }
.xs .xs-notice { margin:0 24px 6px; padding:7px 10px; color:#ffdfae; background:#473725; border-radius:6px; font-size:13px }
.xs .xs-divider { border-top:1px solid #ffffff20; padding-top:10px; margin-top:3px }
.xs .xs-caption { color:var(--muted); letter-spacing:normal; font-size:12px; text-transform:none; font-weight:500 }
.xs .xs-settings, .xs .xs-installed { gap:12px }
.xs .xs-check { display:grid; grid-template-columns:20px 110px minmax(0,1fr) auto; gap:8px; min-height:29px;
  align-items:center; line-height:1.35; border-radius:4px }
.xs .xs-check:focus { outline:2px solid white; outline-offset:2px }
.xs .xs-check .xs-btn { min-width:158px!important; padding-inline:12px!important; width:auto!important; max-width:225px }
.xs .xs-check strong { font-weight:600 }
.xs .xs-check.xs-run { border-top:1px solid #ffffff20; padding-top:10px; border-radius:0; align-items:start }
.xs .xs-evidence { color:#d2ddea; font-size:13px; margin-top:3px }
.xs .xs-option { justify-content:space-between; text-align:left; flex-wrap:wrap; padding:8px 10px!important; gap:4px 8px }
.xs .xs-option .xs-muted { width:100%; font-weight:400 }
.xs .xs-option-name { font-size:14px }
.xs .xs-installed .xs-card { gap:5px; font-size:13px }
.xs .xs-component { display:grid; grid-template-columns:1.2fr 1.4fr .55fr 1fr .49fr; align-items:center; gap:12px; min-width:0 }
.xs .xs-component > * { min-width:0 }
.xs .xs-component.xs-muted { margin-top:3px }
.xs .xs-component .xs-btn { min-height:29px; padding-block:4px!important }
.xs .xs-inset { padding:8px 12px; background:#171f29; border-radius:5px; font-size:13px }
.xs .xs-file { width:100%; font-size:13px }
.xs .xs-file > :last-child { text-align:right; min-width:25%; color:var(--muted) }
.xs .xs-library { row-gap:7px }
.xs .xs-library .xs-library-btn { flex-direction:column; align-items:stretch; gap:3px; min-height:54px;
  text-align:left; padding:7px 12px!important; font-size:14px!important }
.xs .xs-library-btn:not(.xs-selected) { background:var(--panel)!important }
.xs .xs-library-line { font-weight:600; width:100% }
.xs .xs-library .xs-muted { font-size:12px; line-height:1.3; font-weight:400 }
.xs .xs-library .xs-badge { margin-left:9px; color:var(--accent); white-space:nowrap }
.xs .xs-library .xs-selected .xs-muted { color:#deebfa }
.xs .xs-diagnostics { display:flex; flex-direction:column; gap:12px }
.xs .xs-diagnostics .xs-card { gap:5px }
.xs .xs-diagnostics .xs-detail { font-size:13px; display:flex; justify-content:space-between; align-items:baseline; gap:10px; width:100%; min-width:0 }
.xs .xs-detail b { font-weight:600; flex:none }
.xs .xs-detail span { text-align:right; color:#e0ebf8 }
.xs .xs-log { white-space:pre-wrap; overflow-wrap:anywhere }
.xs .xs-diagnostics .xs-label .xs-line { min-height:24px }
.xs .xs-refresh { width:84px!important; margin-left:auto!important; min-height:24px; padding-block:3px!important }
@media(max-width:720px) {
  .xs .xs-columns { grid-template-columns:minmax(0,1fr) }
  .xs .xs-heading { flex-wrap:wrap; gap:6px }
  .xs .xs-heading h1 { width:100%; font-size:16px }
  .xs .xs-tabs { flex:1; min-width:0 }
  .xs .xs-check { grid-template-columns:20px minmax(0,1fr) }
  .xs .xs-check > :nth-child(n+3) { grid-column:2; max-width:100% }
  .xs .xs-component { grid-template-columns:repeat(2,minmax(0,1fr)); gap:4px }
  .xs .xs-component.xs-muted { display:none }
  .xs .xs-component .xs-summary { grid-column:span 2 }
  .xs .xs-line { flex-wrap:wrap }
}
`;

// Steam resolves the field class names at runtime. Only tighten our own rows.
export function steamCss() {
  const d = gamepadDialogClasses;
  if (!d?.Field) return "";
  const first = (name?: string) => name ? "." + name.split(" ")[0] : "";
  const field = `.xs ${first(d.Field)}`;
  return `
${field}, ${field}${first(d.StandardPadding)}, ${field}${first(d.CompactPadding)} { padding:5px 0!important; margin:0!important;
  --field-negative-horizontal-margin:0px; --field-row-children-spacing:6px }
${field}::after { display:none }
.xs-full ${first(d.Field)}:is(:focus-within,.gpfocus,.gpfocuswithin) { outline:2px solid white!important; outline-offset:1px; border-radius:6px }
.xs ${first(d.FieldLabelRow)} { margin-bottom:1px!important }
.xs ${first(d.FieldLabel)} { font-size:14px; line-height:17px }
.xs ${first(d.FieldDescription)} { font-size:12px; line-height:16px; margin-top:2px }
${d.Disabled ? `${field}${first(d.Disabled)} { opacity:.8!important }` : ""}
.xs-full ${first(d.FieldLabel)} { width:100% }
.xs-full ${first(d.Toggle)} { transform:scale(.9); transform-origin:right center }
`;
}
