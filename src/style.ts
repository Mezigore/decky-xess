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
.xs .xs-btn.xs-link { background:transparent!important; color:var(--accent)!important }
.xs .xs-btn.xs-selected { background:#225076!important; color:white!important; box-shadow:inset 0 -2px var(--accent)!important }
.xs .xs-btn.xs-accent { background:var(--accent)!important; color:#102539!important; margin-top:8px!important }
.xs .xs-btn.xs-danger { background:#532d31!important; color:#ffccc1!important }
.xs .xs-btn:hover:not(:disabled) { filter:brightness(1.2) }
.xs .xs-btn:focus, .xs .xs-btn.gpfocus { outline:2px solid white!important; outline-offset:1px }
.xs .xs-btn:disabled, .xs .xs-btn.Disabled { opacity:.65 }
.xs .xs-btn::before { display:none!important }
.xs .xs-label, .xs .xs-badge, .xs .xs-chip { color:var(--muted); font-weight:650; font-size:11px; letter-spacing:.08em; text-transform:uppercase }
.xs .xs-label { margin:13px 0 3px }
.xs .xs-muted { font-size:12px; line-height:1.4; color:var(--muted) }
.xs .xs-header { background:#151d27; border-radius:9px; padding:10px 11px; font-size:13px }
.xs .xs-status { padding-bottom:8px; margin-bottom:8px; border-bottom:1px solid #ffffff20 }
.xs .xs-status strong { font-size:15px; font-weight:650 }
.xs .xs-status i { display:inline-block; width:7px; height:7px; border-radius:50%; margin-right:6px; background:var(--tone); vertical-align:2px }
.xs .xs-ok { --tone:#79e5b8 }
.xs .xs-ready { --tone:var(--accent) }
.xs .xs-warn { --tone:#ffcb83 }
.xs .xs-block { --tone:#ff9d99 }
.xs .xs-off { --tone:#c0c9d4 }
.xs .xs-chip, .xs .xs-badge { flex:none; font-size:10px; letter-spacing:.05em }
.xs .xs-chip { color:var(--tone); background:color-mix(in srgb,var(--tone) 13%,transparent); padding:3px 6px; border-radius:5px }
.xs .xs-game { font-size:14px; font-weight:600 }
.xs .xs-value { margin-top:4px; color:#e0ebf8 }
.xs .xs-header .xs-muted { margin-top:4px }
.xs .xs-strip { margin-top:7px; padding:7px 10px; border-radius:6px; font-size:12px; background:#1a3246; white-space:pre-wrap }
.xs .xs-track { height:4px; margin-top:6px; border-radius:3px; background:#ffffff26 }
.xs .xs-track div { height:100%; background:var(--accent); border-radius:inherit }
.xs .xs-feature { padding:6px 0 }
.xs .xs-fg { margin:5px 0 6px }
.xs .xs-nav { padding-top:11px; margin-top:12px; border-top:1px solid #ffffff20 }
.xs .xs-nav .xs-link { margin-top:4px!important }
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
.xs ${first(d.FieldLabelRow)} { margin-bottom:1px!important }
.xs ${first(d.FieldLabel)} { font-size:14px; line-height:17px }
.xs ${first(d.FieldDescription)} { font-size:12px; line-height:16px; margin-top:2px }
`;
}
