// Adapted from decky-atlas8 (BSD-3-Clause, see LICENSE).
// Copyright (c) 2026, David Melikidze; Original Copyright (c) 2022-2024, Steam Deck Homebrew.
import { DialogButton, Focusable, Navigation, QuickAccessTab, ScrollPanelGroup } from "@decky/ui";
import type { FC, ReactNode } from "react";
import type { CardState, GameCard, GlobalStatus, Report } from "./backend";
import type { Operation } from "./ops";
import { headline, playerResult, Step } from "./panel";
import type { Badge } from "./subject";

export function Section({ children }: { children: ReactNode }) {
  return <div className="xs-label">{children}</div>;
}

const tone: Record<CardState, string> = {
  verified: "xs-ok", ready: "xs-ready", unverified: "xs-warn", wont_start: "xs-block", off: "xs-off", none: "xs-off",
};

export function Chip({ state, chip }: Pick<GameCard, "state" | "chip">) {
  return <span className={`xs-chip ${tone[state]}`}>{chip}</span>;
}

export function Header({ r, g, step, name, badge, readOnly }: {
  r: Report | null; g: GlobalStatus | null; step: Step; name: string | null;
  badge: Badge; readOnly: boolean;
}) {
  const { title, state, chip, hint } = headline(r, g, step);
  const time = r?.last_run?.start_text?.match(/\b\d\d:\d\d/)?.[0];
  const fg = r?.settings?.fg;
  return <div className="xs-header">
    <div className={`xs-line xs-status ${tone[state]}`}>
      <strong><i aria-hidden="true" />{title}</strong><Chip state={state} chip={chip} />
    </div>
    <div className="xs-line xs-game">
      <span>{name ?? (step.reading ? "Checking game…" : "No game selected")}</span>
      {badge && <span className="xs-badge">{badge === "last" ? "Last played" : badge}</span>}
    </div>
    {r?.found && <>
      {r.card && <div className="xs-value">{r.card.path}</div>}
      <div className="xs-muted">{time && `Last run ${time} · `}Overlay {r.settings?.overlay ? "on" : "off"} · FG {fg ? `${fg}×${r.fg?.route === "fsr" ? " via FSR" : ""}` : "off"}</div>
    </>}
    {hint && <div className="xs-muted">{hint}</div>}
    {readOnly && !hint?.includes("Read-only") && <div className="xs-muted">Read-only mode on · See Diagnostics</div>}
  </div>;
}

export function Strip({ op }: { op: Operation }) {
  const p = op.progress;
  if (!op.busy && !op.status) return null;
  const percent = p?.total ? Math.min(100, Math.floor(p.done * 100 / p.total)) : undefined;
  return <div className="xs-strip" role="status">
    {op.busy ? <>
      <div className="xs-line"><span>{p?.stage ?? op.busy}</span>{percent !== undefined && <b>{percent}%</b>}</div>
      {percent !== undefined && <div className="xs-track"><div style={{ width: `${percent}%` }} /></div>}
    </> : playerResult(op.status ?? "")}
  </div>;
}

export function Row({ children }: { children: ReactNode }) {
  return <Focusable flow-children="row" className="xs-row">{children}</Focusable>;
}

export function Button({ children, active, disabled, action, className = "", label }: {
  children: ReactNode; active?: boolean; disabled?: boolean; action: () => void; className?: string; label?: string;
}) {
  return <DialogButton className={`xs-btn ${active ? "xs-selected" : ""} ${className}`} disabled={disabled}
    focusable={!disabled} aria-label={label} aria-pressed={active} onClick={action}>{children}</DialogButton>;
}

export function Segments<T extends string>({ labels, value, select, disabled }: {
  labels: readonly T[]; value: string; select: (label: T) => void; disabled?: boolean;
}) {
  return <Row>{labels.map((label) => <Button key={label} active={label === value} disabled={disabled}
    action={() => { if (label !== value) select(label); }}>{label}</Button>)}</Row>;
}

export function Choices({ label, description, options, value, disabled, select }: {
  label?: string; description?: string; options: string[]; value: number; disabled: boolean; select: (i: number) => void;
}) {
  return <Focusable flow-children="column" className="xs-stack">
    {label && <div>{label}</div>}
    {description && <div className="xs-muted">{description}</div>}
    {options.map((text, i) => <Button key={i} active={value === i} disabled={disabled} action={() => select(i)}>{text}</Button>)}
  </Focusable>;
}

export function Card({ title, children, action }: { title: string; children: ReactNode; action?: ReactNode }) {
  return <Focusable flow-children="column" className="xs-card">
    <Section><div className="xs-line">{title}{action}</div></Section>{children}
  </Focusable>;
}

const tabs = ["Games", "Game settings", "Diagnostics"] as const;
export type Tab = typeof tabs[number];

function closePage() {
  try {
    Navigation.NavigateBack();
    Navigation.OpenQuickAccessMenu(QuickAccessTab.Decky);
    // Decky clears its current plugin when the side menu closes. Restore the manifest name.
    const loader = (window as Window & { DeckyPluginLoader?: { deckyState?: { setActivePlugin?: (name: string) => void } } }).DeckyPluginLoader;
    loader?.deckyState?.setActivePlugin?.("decky-xess");
  } catch (error) { console.warn("decky-xess: returning to Quick Access", error); }
}

// Steam only follows D-pad focus inside a native scroll panel. Reset the scroll
// position when changing tabs, but leave the heading and its focus mounted.
const Scroll = ScrollPanelGroup as unknown as FC<{ children: ReactNode; className: string }>;
export function Page({ name, tab, select, children, notes }: {
  name: string | null; tab: Tab; select: (tab: Tab) => void; children: ReactNode; notes: ReactNode;
}) {
  return <Focusable flow-children="column" className="xs-page" onCancel={(e) => { e.stopPropagation(); closePage(); }}>
    <Focusable flow-children="row" className="xs-heading">
      <h1><small>XESS</small>{name && <> · {name}</>}</h1>
      <div className="xs-tabs"><Segments labels={tabs} value={tab} select={select} /></div>
      <Button className="xs-done" action={closePage}>Done</Button>
    </Focusable>
    {notes}
    <Scroll key={tab} className="xs-scroll"><div className="xs-body">{children}</div></Scroll>
  </Focusable>;
}
