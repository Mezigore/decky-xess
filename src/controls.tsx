// Adapted from decky-atlas8 (BSD-3-Clause, see LICENSE).
// Copyright (c) 2026, David Melikidze; Original Copyright (c) 2022-2024, Steam Deck Homebrew.
import { DialogButton, Focusable } from "@decky/ui";
import type { ReactNode } from "react";
import type { GlobalStatus, Report } from "./backend";
import type { Operation } from "./ops";
import { ChipText, headline, pathText, playerResult, Step } from "./panel";
import type { Badge } from "./subject";

export function Section({ children }: { children: ReactNode }) {
  return <div className="xs-label">{children}</div>;
}

const tone: Record<ChipText, string> = {
  Verified: "xs-ok", Ready: "xs-ready", "Not verified": "xs-warn", "Won't start": "xs-block",
  Off: "xs-off", "No XeSS path": "xs-off",
};

export function Chip({ text }: { text: ChipText }) {
  return <span className={`xs-chip ${tone[text]}`}>{text}</span>;
}

export function Header({ r, g, step, name, badge, readOnly }: {
  r: Report | null; g: GlobalStatus | null; step: Step; name: string | null;
  badge: Badge; readOnly: boolean;
}) {
  const { title, chip, hint } = headline(r, g, step);
  const time = r?.last_run?.start_text?.match(/\b\d\d:\d\d/)?.[0];
  const fg = r?.settings?.fg;
  return <div className="xs-header">
    <div className={`xs-line xs-status ${tone[chip]}`}>
      <strong><i aria-hidden="true" />{title}</strong><Chip text={chip} />
    </div>
    <div className="xs-line xs-game">
      <span>{name ?? (step.reading ? "Checking game…" : "No game selected")}</span>
      {badge && <span className="xs-badge">{badge === "last" ? "Last played" : badge}</span>}
    </div>
    {r?.found && <>
      <div className="xs-value">{pathText(r, g)}</div>
      <div className="xs-muted">{time && `Last run ${time} · `}Overlay {r.settings?.overlay ? "on" : "off"} · FG {fg ? `${fg}×` : "off"}</div>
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

export function Button({ children, active, disabled, action, className = "" }: {
  children: ReactNode; active?: boolean; disabled?: boolean; action: () => void; className?: string;
}) {
  return <DialogButton className={`xs-btn ${active ? "xs-selected" : ""} ${className}`} disabled={disabled}
    focusable={!disabled} aria-pressed={active} onClick={action}>{children}</DialogButton>;
}

export function Segments<T extends string>({ labels, value, select, disabled }: {
  labels: readonly T[]; value: string; select: (label: T) => void; disabled?: boolean;
}) {
  return <Row>{labels.map((label) => <Button key={label} active={label === value} disabled={disabled}
    action={() => { if (label !== value) select(label); }}>{label}</Button>)}</Row>;
}

export function Choices({ label, description, options, value, disabled, select }: {
  label: string; description?: string; options: string[]; value: number; disabled: boolean; select: (i: number) => void;
}) {
  return <Focusable flow-children="column" className="xs-stack">
    <div>{label}</div>
    {description && <div className="xs-muted">{description}</div>}
    {options.map((text, i) => <Button key={i} active={value === i} disabled={disabled} action={() => select(i)}>{text}</Button>)}
  </Focusable>;
}
