export function installComputeStyle() {
  if (document.getElementById?.('vos-compute-style')) return
  const style = document.createElement('style')
  style.id = 'vos-compute-style'
  style.textContent = `
    .vos-compute-shell {
      --vos-panel: var(--background, var(--p-surface-900, #1b1b1b));
      --vos-surface: color-mix(in srgb, var(--vos-panel) 94%, var(--foreground, #fff));
      --vos-surface-2: color-mix(in srgb, var(--vos-panel) 97%, var(--foreground, #fff));
      --vos-border: color-mix(in srgb, var(--vos-panel) 88%, var(--foreground, #fff));
      --vos-text: var(--foreground, var(--p-text-color, #f4f5f7));
      --vos-muted: var(--muted-foreground, var(--p-text-muted-color, #a0a0a0));
      --vos-control: var(--p-surface-600, #4b4c50);
      --vos-success: #4a7c4a;
      --vos-danger: #7c4a4a;
      display: flex; flex-direction: column; min-height: 100%; font-size: 12px;
      color: var(--vos-text); background: var(--vos-panel);
    }
    .vos-compute-header { position: sticky; top: 0; z-index: 2; display: flex; align-items: center;
      justify-content: space-between; gap: 8px; height: 36px; padding: 0 10px;
      background: var(--vos-panel); border-bottom: 1px solid var(--vos-border); }
    .vos-compute-header h2 { margin: 0; font-size: 11px; font-weight: 500; letter-spacing: .04em;
      text-transform: uppercase; color: var(--vos-text); }
    .vos-compute-header button { display: inline-flex; align-items: center; justify-content: center;
      width: 24px; height: 24px; padding: 0; color: var(--vos-muted); background: transparent;
      border: 0; border-radius: 4px; cursor: pointer; }
    .vos-compute-header button:hover { color: var(--vos-text);
      background: color-mix(in srgb, var(--vos-control) 45%, transparent); }
    .vos-compute-tabs { position: sticky; top: 36px; z-index: 2; display: flex; gap: 4px;
      padding: 8px 12px; background: var(--vos-panel); border-bottom: 1px solid var(--vos-border); }
    .vos-compute-tab { flex: 1; display: inline-flex; align-items: center; justify-content: center; gap: 5px;
      height: 28px; padding: 0 8px; font: inherit; font-size: 11px; font-weight: 500; color: var(--vos-muted);
      cursor: pointer; border: 1px solid transparent; border-radius: 4px; background: transparent;
      transition: color .2s, background-color .2s, border-color .2s; }
    .vos-compute-tab:hover { color: var(--vos-text);
      background: color-mix(in srgb, var(--vos-control) 35%, transparent); }
    .vos-compute-tab.active { color: var(--vos-text); background: var(--vos-surface);
      border-color: var(--vos-border); }
    .vos-compute-tab:focus-visible { outline: 2px solid var(--primary, #3b82f6); outline-offset: 1px; }
    .vos-compute[hidden] { display: none; }
    .vos-compute { display: flex; flex-direction: column; gap: 12px; padding: 12px; min-width: 0; }
    .vos-compute section { display: flex; flex-direction: column; gap: 10px; min-width: 0; padding: 10px;
      border-radius: 8px; background: var(--vos-surface); border: 1px solid var(--vos-border);
      box-shadow: 0 1px 3px rgba(0, 0, 0, .25); }
    .vos-compute h3 { display: flex; align-items: center; justify-content: space-between; gap: 8px;
      margin: 0; font-size: 12px; font-weight: 600; color: var(--vos-text); }
    .vos-section-title { display: inline-flex; align-items: center; gap: 6px; min-width: 0; }
    .vos-section-icon { font-size: 14px; color: var(--vos-muted); opacity: .9; }
    .vos-compute p { margin: 0; }
    .vos-compute .muted { color: var(--vos-muted); font-size: 11px; line-height: 1.4; }
    .vos-compute .status { align-self: stretch; display: flex; align-items: center; justify-content: center;
      gap: 6px; padding: 5px 10px; border-radius: 4px; font-size: 11px; line-height: 1.2;
      color: var(--vos-muted); background: color-mix(in srgb, var(--vos-control) 30%, transparent);
      border: 1px solid color-mix(in srgb, var(--vos-border) 70%, transparent); }
    .vos-compute .status:empty { display: none; }
    .vos-compute .status::before { content: ''; width: 6px; height: 6px; border-radius: 50%;
      background: currentColor; opacity: .8; }
    .vos-compute .status.vos-status-ok { color: #6bd06b;
      border-color: color-mix(in srgb, var(--vos-success) 55%, transparent); }
    .vos-compute .status.vos-status-warn { color: #f0ad4e;
      border-color: color-mix(in srgb, #f0ad4e 45%, transparent); }
    .vos-compute .status.vos-status-loading::before { animation: vos-pulse 1.2s ease-in-out infinite; }
    @keyframes vos-pulse {
      0%, 100% { opacity: 1; transform: scale(.85); }
      50% { opacity: .35; transform: scale(1.15); }
    }
    .vos-compute .fields { display: grid; grid-template-columns: 1fr; gap: 8px; }
    .vos-compute label { display: flex; flex-direction: column; gap: 4px; min-width: 0;
      font-size: 11px; font-weight: 500; color: var(--vos-muted); }
    .vos-compute input, .vos-compute select { box-sizing: border-box; min-width: 0; width: 100%; height: 28px;
      padding: 0 8px; font: inherit; font-size: 12px; color: var(--vos-text); outline: none;
      border-radius: 4px; border: 1px solid var(--vos-border);
      background: var(--vos-surface-2); transition: border-color .2s, box-shadow .2s; }
    .vos-compute input::placeholder { color: var(--vos-muted); opacity: .75; }
    .vos-compute input:focus, .vos-compute select:focus {
      border-color: var(--primary, #3b82f6); box-shadow: 0 0 0 1px var(--primary, #3b82f6); }
    .vos-list { display: flex; flex-direction: column; gap: 8px; }
    .vos-item { display: flex; align-items: flex-start; gap: 8px; min-width: 0; padding: 8px 10px;
      border-radius: 4px; background: var(--vos-surface-2);
      border: 1px solid color-mix(in srgb, var(--vos-border) 80%, transparent);
      transition: background-color .2s ease, border-color .2s ease; }
    .vos-item:hover { background: color-mix(in srgb, var(--vos-surface-2) 92%, var(--vos-text));
      border-color: color-mix(in srgb, var(--vos-border) 65%, var(--vos-text)); }
    .vos-item-main { display: flex; flex-direction: column; gap: 3px; min-width: 0; flex: 1; }
    .vos-item-line { display: flex; align-items: center; gap: 6px; min-width: 0; }
    .vos-item-title { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
      font-size: 12px; font-weight: 600; color: var(--vos-text); }
    .vos-item-detail { overflow-wrap: anywhere; font-size: 11px; line-height: 1.35;
      color: var(--vos-muted); }
    .vos-item-main .vos-item-detail { display: -webkit-box; -webkit-box-orient: vertical;
      -webkit-line-clamp: 2; overflow: hidden; }
    .vos-mono { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 10.5px; }
    .vos-badge { display: inline-flex; align-items: center; gap: 4px; flex-shrink: 0; max-width: 48%;
      padding: 1px 6px; border-radius: 4px; font-size: 10px; line-height: 15px; font-weight: 500;
      color: var(--vos-muted); background: color-mix(in srgb, var(--vos-control) 40%, transparent);
      border: 1px solid color-mix(in srgb, var(--vos-border) 75%, transparent);
      overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .vos-state::before { content: ''; width: 5px; height: 5px; border-radius: 50%; background: currentColor; }
    .vos-tone-ok { color: #6bd06b; border-color: color-mix(in srgb, var(--vos-success) 55%, transparent);
      background: color-mix(in srgb, var(--vos-success) 22%, transparent); }
    .vos-tone-warn { color: #f0ad4e; border-color: color-mix(in srgb, #f0ad4e 45%, transparent);
      background: color-mix(in srgb, #f0ad4e 14%, transparent); }
    .vos-tone-danger { color: #e38888; border-color: color-mix(in srgb, var(--vos-danger) 65%, transparent);
      background: color-mix(in srgb, var(--vos-danger) 24%, transparent); }
    .vos-deployment { flex-direction: column; align-items: stretch; }
    .vos-deployment .vos-item-line { justify-content: space-between; }
    .vos-deployment .vos-badge { max-width: 60%; }
    .vos-item-actions { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
    .vos-deployment > .vos-item-actions { margin-top: 2px; }
    .vos-compute .row { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; margin-top: 2px; }
    .vos-compute .row button { min-width: 64px; }
    .vos-compute .error:empty, .vos-compute .ok:empty { display: none; }
    .vos-compute .error { color: #e38888; }
    .vos-compute .error:not(:empty), .vos-compute .ok:not(:empty) { padding: 6px 8px;
      border-radius: 4px; font-size: 11px; line-height: 1.35; overflow-wrap: anywhere; }
    .vos-compute .error:not(:empty) {
      background: color-mix(in srgb, var(--vos-danger) 24%, transparent);
      border: 1px solid color-mix(in srgb, var(--vos-danger) 60%, transparent); }
    .vos-compute .ok { color: #6bd06b; }
    .vos-compute .ok:not(:empty) {
      background: color-mix(in srgb, var(--vos-success) 22%, transparent);
      border: 1px solid color-mix(in srgb, var(--vos-success) 50%, transparent); }
    .vos-empty { padding: 16px 10px; border-radius: 4px; text-align: center; font-size: 11px;
      line-height: 1.45; color: var(--vos-muted); background: transparent;
      border: 1px dashed color-mix(in srgb, var(--vos-border) 85%, transparent); }
    .vos-compute button { display: inline-flex; align-items: center; justify-content: center; gap: 5px;
      height: 26px; padding: 0 12px; font: inherit; font-size: 11px; font-weight: 500; line-height: 1;
      color: #fff; cursor: pointer; white-space: nowrap; border: 0; border-radius: 4px;
      background: var(--vos-control); transition: filter .2s, opacity .2s; }
    .vos-compute button:hover { filter: brightness(1.18); }
    .vos-compute button:disabled { opacity: .6; cursor: not-allowed; }
    .vos-compute button:focus-visible { outline: 2px solid var(--primary, #3b82f6); outline-offset: 1px; }
    .vos-compute button.primary { background: var(--vos-success); }
    .vos-compute button.danger { background: var(--vos-danger); }
    .vos-compute h3 button { height: 22px; padding: 0 8px; font-size: 10.5px; }
    .vos-icon { font-size: 13px; line-height: 1; flex-shrink: 0; }
    @media (prefers-reduced-motion: reduce) {
      .vos-compute .status.vos-status-loading::before { animation: none; }
      .vos-compute button, .vos-item, .vos-compute input, .vos-compute select { transition: none; }
    }
  `
  document.head.append(style)
}
