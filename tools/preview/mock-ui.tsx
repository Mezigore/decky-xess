// Adapted from decky-atlas8's tools/preview (BSD-3-Clause, see LICENSE).
// Copyright (c) 2026, David Melikidze; Original Copyright (c) 2022-2024, Steam Deck Homebrew.
//
// Off-device stand-ins for @decky/ui. Steam's real components resolve from its webpack modules at run time, so the
// preview copies their measured CSS instead (decky-atlas8, 2026-12-22, read-only CEF on the Atlas 8): field padding
// 12 px, 6 px between fields, label 16/20 px, description 12/16 px, toggle 38x22. Buttons, section titles and the
// progress bar are approximations (not measured).
import { ReactNode } from 'react';
import { createRoot } from 'react-dom/client';

export const gamepadDialogClasses = {
  Field: 'sField', StandardPadding: 'sStandardPadding', CompactPadding: 'sCompactPadding', FieldLabelRow: 'sLabelRow',
  FieldLabel: 'sLabel', FieldDescription: 'sDescription', FieldChildren: 'sFieldChildren', Toggle: 'sToggle',
  WithBottomSeparator: 'sSeparator', Disabled: 'sDisabled',
};
export const staticClasses = { Title: 'sTitle', PanelSectionTitle: 'sPanelSectionTitle', Text: 'sText', Label: 'sTextLabel' };
export const quickAccessMenuClasses = { PanelSection: 'sPanelSection', PanelSectionTitle: 'sPanelSectionTitle' };

export const steamBaseCss = `
.sField { display:flex; flex-direction:column; padding:12px 12px; position:relative; color:#dcdedf; box-sizing:border-box }
.sField + .sField { margin-top:6px }
.sLabelRow { display:flex; justify-content:space-between; align-items:center; margin-bottom:6px; gap:12px }
.sLabelRow:empty { display:none }
.sLabel { font-size:16px; line-height:20px; color:#dcdedf; display:flex; min-width:0 }
.sDescription { color:#b8bcbf; margin-top:4px; font-size:12px; line-height:16px }
.sFieldBelow { display:flex; min-width:0 }
.sToggleRow { display:flex; justify-content:space-between; align-items:center; gap:12px }
.sToggle { width:38px; height:22px; border-radius:16px; background:#ffffff26; position:relative; flex:0 0 auto }
.sToggle.on { background:#1a9fff }
.sToggle::after { content:''; position:absolute; top:2px; left:2px; width:18px; height:18px; border-radius:50%; background:#fff }
.sToggle.on::after { left:18px }
.sDisabled { opacity:.5 }
.sPanelSection { padding:0 0 8px }
.sPanelSectionTitle { font-size:12px; line-height:20px; font-weight:700; text-transform:uppercase; letter-spacing:.04em;
  color:#dcdedf; padding:8px 12px 0 }
.sTitle { font-size:20px; font-weight:700; color:#fff; padding:10px 12px }
.DialogButton { cursor:pointer; width:100%; min-height:36px; padding:6px 12px; border:0; border-radius:2px;
  background:#3d4450; color:#fff; font:inherit; font-size:14px; box-sizing:border-box }
.DialogButton:disabled { opacity:.5; cursor:default }
.sProgress { height:6px; border-radius:3px; background:#ffffff26; overflow:hidden; width:100% }
.sProgress div { height:100%; background:#1a9fff }
.sDropdown { display:flex; justify-content:space-between; align-items:center; gap:8px }
.sModalLayer { position:fixed; inset:0; z-index:20; background:#000a; display:flex; align-items:center; justify-content:center }
.sModal { width:min(560px, 90vw); background:#23262e; color:#dcdedf; padding:24px; border-radius:4px; box-sizing:border-box }
.sModal .sHeader { font-size:22px; font-weight:700; margin-bottom:12px }
.sModal .sBody { font-size:14px; line-height:20px; margin-bottom:20px }
.sTabs { display:flex; gap:4px; margin-bottom:8px }
`;

type Any = Record<string, any> & { children?: ReactNode; className?: string };
// Steam's focus engine props, which are not DOM attributes.
const steamOnly = ['flow-children', 'onCancel', 'onActivate', 'focusable', 'noFocusRing', 'onOKButton', 'onSecondaryButton',
  'onOptionsButton', 'onCancelButton', 'onMenuButton', 'onGamepadFocus', 'onGamepadBlur', 'focusWithinClassName',
  'focusClassName', 'actionDescriptionMap', 'onOKActionDescription', 'onSecondaryActionDescription',
  'onCancelActionDescription', 'onOptionsActionDescription', 'onMenuActionDescription', 'navEntryPreferPosition',
  'preferredFocus', 'noFocusRingOnMount', 'highlightOnFocus', 'bottomSeparator', 'childrenLayout',
  'childrenContainerWidth', 'inlineWrap', 'padding', 'autoFocus', 'retainFocus', 'focusableIfNoChildren', 'nFocusIndex'];
const strip = (props: Any) => Object.fromEntries(Object.entries(props).filter(([k]) => !steamOnly.includes(k)));

export const Focusable = (props: Any) => <div {...strip(props)} onKeyDown={event => {
  if (event.key === 'Escape' && typeof props.onCancel === 'function') props.onCancel(event);
}} />;
export const ScrollPanelGroup = (props: Any) => <div {...strip(props)} />;
export const ScrollPanel = ScrollPanelGroup;
export const PanelSection = ({ title, children }: Any) =>
  <div className="sPanelSection">{title ? <div className="sPanelSectionTitle">{title}</div> : null}{children}</div>;
export const PanelSectionRow = ({ children }: Any) => <div className="sPanelSectionRow">{children}</div>;

export const DialogButton = ({ children, className, disabled, onClick, style, ref }: Any) =>
  <button ref={ref} className={'DialogButton ' + (className ?? '')} disabled={!!disabled} style={style}
    onClick={onClick}>{children}</button>;
export const DialogButtonPrimary = DialogButton;
export const DialogButtonSecondary = DialogButton;

export function Field({ label, description, children, childrenLayout, icon, className, disabled, focusable, style }: Any) {
  const below = childrenLayout === 'below';
  return <div className={`sField sStandardPadding ${className ?? ''} ${disabled ? 'sDisabled' : ''}`} style={style}
    tabIndex={focusable ? 0 : undefined}>
    {label || icon || (!below && children) ? <div className="sLabelRow">
      <div className="sLabel">{icon}{label}</div>{!below && children ? <div className="sFieldChildren">{children}</div> : null}
    </div> : null}
    {below && children ? <div className="sFieldBelow">{children}</div> : null}
    {description ? <div className="sDescription">{description}</div> : null}
  </div>;
}

export const ButtonItem = ({ label, description, layout, onClick, disabled, children, icon }: Any) =>
  <Field label={label} icon={icon} description={description} childrenLayout={layout === 'below' ? 'below' : 'inline'}>
    <DialogButton disabled={disabled} onClick={onClick}>{children}</DialogButton>
  </Field>;

export function ToggleField({ label, description, checked, onChange, disabled, icon }: Any) {
  const on = !!checked;
  return <div className={`sField sStandardPadding ${disabled ? 'sDisabled' : ''}`} role="switch" aria-checked={on}
    aria-disabled={!!disabled} tabIndex={disabled ? -1 : 0} onClick={() => !disabled && onChange?.(!on)}>
    <div className="sToggleRow"><div><div className="sLabel">{icon}{label}</div>
      {description ? <div className="sDescription">{description}</div> : null}</div>
      <div className={'sToggle' + (on ? ' on' : '')} /></div>
  </div>;
}
export const Toggle = ({ value, onChange, disabled }: Any) =>
  <div role="switch" aria-checked={!!value} className={'sToggle' + (value ? ' on' : '')} onClick={() => !disabled && onChange?.(!value)} />;

export const ProgressBar = ({ nProgress, indeterminate }: Any) =>
  <div className="sProgress" role="progressbar" aria-valuenow={indeterminate ? undefined : nProgress}>
    <div style={{ width: indeterminate ? '30%' : `${nProgress ?? 0}%` }} /></div>;
export const ProgressBarWithInfo = ({ label, description, sOperationText, sTimeRemaining, nProgress, indeterminate }: Any) =>
  <Field label={label} description={description} childrenLayout="below">
    <div style={{ width: '100%' }}>
      {sOperationText ? <div className="sDescription">{sOperationText}{sTimeRemaining ? ` · ${sTimeRemaining}` : ''}</div> : null}
      <ProgressBar nProgress={nProgress} indeterminate={indeterminate} />
    </div>
  </Field>;
export const ProgressBarItem = ProgressBarWithInfo;
export const Spinner = () => <span className="sSpinner">…</span>;
export const SteamSpinner = Spinner;

export function Dropdown({ rgOptions = [], selectedOption, onChange, strDefaultLabel, disabled }: Any) {
  const index = rgOptions.findIndex((o: Any) => o.data === selectedOption);
  return <select aria-label={strDefaultLabel ?? 'Dropdown'} disabled={!!disabled} className="DialogButton"
    value={index} onChange={e => onChange?.(rgOptions[Number(e.target.value)])}>
    {index < 0 ? <option value={-1}>{strDefaultLabel ?? ''}</option> : null}
    {rgOptions.map((o: Any, i: number) => <option key={i} value={i}>{String(o.label)}</option>)}
  </select>;
}
export const DropdownItem = ({ label, description, ...rest }: Any) =>
  <Field label={label} description={description} childrenLayout="below"><Dropdown {...rest} /></Field>;

export const ModalRoot = ({ children, className }: Any) => <div className={'sModal ' + (className ?? '')} role="dialog">{children}</div>;
export const DialogHeader = ({ children }: Any) => <div className="sHeader">{children}</div>;
export const DialogBodyText = ({ children, style }: Any) => <div className="sBody" style={style}>{children}</div>;
export const DialogBody = ({ children }: Any) => <div>{children}</div>;
export const DialogFooter = DialogBody;
export const ConfirmModal = ({ strTitle, strDescription, strOKButtonText, strCancelButtonText, onOK, onCancel, closeModal }: Any) =>
  <ModalRoot><DialogHeader>{strTitle}</DialogHeader><DialogBodyText>{strDescription}</DialogBodyText>
    <div style={{ display: 'flex', gap: 16 }}>
      <DialogButton onClick={() => { onCancel?.(); closeModal?.(); }}>{strCancelButtonText ?? 'Cancel'}</DialogButton>
      <DialogButton onClick={() => { onOK?.(); closeModal?.(); }}>{strOKButtonText ?? 'Confirm'}</DialogButton>
    </div></ModalRoot>;

/** One modal layer like Steam's: Close() removes it and calls fnOnClose. */
export function showModal(element: ReactNode, _parent?: unknown, props: Any = {}) {
  const layer = document.createElement('div');
  layer.className = 'sModalLayer';
  document.body.appendChild(layer);
  const root = createRoot(layer);
  let open = true;
  const instance = {
    Close() {
      if (!open) return;
      open = false;
      root.unmount();
      layer.remove();
      props.fnOnClose?.();
    },
    Update(next: ReactNode) { root.render(next); },
  };
  root.render(element);
  window.preview.modals.push(instance);
  return instance;
}

export function Tabs({ tabs, activeTab, onShowTab }: Any) {
  const tab = tabs.find((t: Any) => t.id === activeTab) ?? tabs[0];
  return <div><div className="sTabs">{tabs.map((t: Any) =>
    <DialogButton key={t.id} onClick={() => onShowTab?.(t.id)}>{t.title}</DialogButton>)}</div>{tab?.content}</div>;
}
export function SidebarNavigation({ pages, title, page }: Any) {
  const visible = pages.filter((p: Any) => p && p !== 'separator');
  const current = visible.find((p: Any) => p.identifier === page || p.route === page) ?? visible[0];
  return <div style={{ display: 'flex', height: '100%' }}>
    <div style={{ width: 200 }}>{title ? <div className="sTitle">{title}</div> : null}
      {visible.map((p: Any, i: number) => <div key={i} className="sTextLabel">{p.title}</div>)}</div>
    <div style={{ flex: 1, minWidth: 0 }}>{current?.content}</div>
  </div>;
}

export const QuickAccessTab = { Decky: 999 };
export const Router = { MainRunningApp: null as null | { appid: string; display_name: string }, RunningApps: [] as unknown[] };
export const Navigation = {
  Navigate(path: string) { window.preview.navigation.push(['Navigate', path]); window.preview.showPage(path); },
  NavigateBack() { window.preview.navigation.push(['NavigateBack']); window.preview.showPage('qam'); },
  OpenQuickAccessMenu(tab: number) { window.preview.navigation.push(['OpenQuickAccessMenu', tab]); window.preview.showPage('qam'); },
  CloseSideMenus() { window.preview.navigation.push(['CloseSideMenus']); },
};
