export function installRemoteStyle() {
  if (document.getElementById?.('vos-remote-style')) return
  const element = document.createElement('style')
  element.id = 'vos-remote-style'
  element.textContent = `
      .vos-remote-dialog { padding: 0; width: min(620px, 92vw); max-height: 80vh; overflow: auto;
        border-radius: 12px; color: var(--fg-color, #e5e5e5); background: var(--comfy-menu-bg, #22242b);
        border: 1px solid var(--border-color, #484e5b); }
      .vos-remote-dialog::backdrop { background: #0007; }
      .vos-remote-dialog header { display: flex; justify-content: space-between; align-items: center;
        gap: 1rem; padding: 12px 16px; border-bottom: 1px solid var(--border-color, #484e5b); }
      .vos-remote-dialog header h2 { margin: 0; font-size: 15px; font-weight: 600; }
      .vos-remote-dialog header button { padding: .1rem .35rem; font-size: 15px; cursor: pointer;
        color: inherit; background: transparent; border: 0; }
      .vos-remote-dialog .body { padding: 12px 16px 16px; font-size: 13px; }
      .vos-remote-dialog h3 { margin: 10px 0 4px; font-size: 13px; }
      .vos-remote-dialog ul { margin: 0; padding-left: 18px; }
      .vos-remote-dialog li { margin: 3px 0; overflow-wrap: anywhere; }
      .vos-remote-dialog p { margin: 8px 0 0; opacity: .75; }
      .vos-remote-popover { position: fixed; z-index: 1600; display: none; box-sizing: border-box;
        color: var(--fg-color, #e5e5e5); background: var(--comfy-menu-bg, #22242b);
        border: 1px solid var(--border-color, #484e5b); border-radius: 12px;
        box-shadow: 0 8px 28px rgba(0, 0, 0, .45); font-size: 13px; }
      .vos-remote-popover.visible { display: flex; }
      .vos-remote-toolbar { align-items: center; gap: 10px; padding: 8px 12px; white-space: nowrap; }
      .vos-remote-toolbar label { display: flex; align-items: center; gap: 6px; }
      .vos-remote-toolbar select { padding: 4px 8px; border-radius: 6px; color: inherit;
        background: var(--comfy-input-bg, #2c2f38); border: 1px solid var(--border-color, #484e5b); }
      .vos-remote-toolbar button { padding: 4px 8px; border-radius: 6px; cursor: pointer;
        color: inherit; background: transparent; border: 1px solid var(--border-color, #484e5b); }
      .vos-remote-toolbar button:disabled { opacity: .45; cursor: default; }
      .vos-remote-toolbar .vos-remote-hint { opacity: .7; max-width: min(480px, 46vw);
        overflow: hidden; text-overflow: ellipsis; }
      .vos-remote-toolbar button[hidden] { display: none; }
      .vos-remote-recommend-panel { flex-direction: column; gap: 10px; padding: 12px;
        width: min(360px, calc(100vw - 16px)); max-height: 55vh; overflow: auto; }
      .vos-remote-recommend-header { display: flex; justify-content: space-between; align-items: center; gap: 10px;
        padding-bottom: 8px; border-bottom: 1px solid var(--border-color, #484e5b); }
      .vos-remote-recommend-heading { display: flex; align-items: center; gap: 6px; min-width: 0; }
      .vos-remote-recommend-heading-icon { color: #f6d365; font-size: 14px; }
      .vos-remote-recommend-header strong { font-size: 13px; font-weight: 600; color: #f6d365; }
      .vos-remote-recommend-count { padding: 1px 6px; border-radius: 999px; font-size: 11px; font-weight: 600;
        line-height: 16px; color: #f6d365; background: rgba(214, 158, 46, .16);
        border: 1px solid rgba(214, 158, 46, .35); }
      .vos-remote-recommend-toggle-button { display: inline-flex; align-items: center; gap: 5px;
        padding: 4px 8px; border-radius: 6px; cursor: pointer; font-size: 11px; line-height: 16px;
        color: inherit; background: var(--comfy-input-bg, #2c2f38);
        border: 1px solid var(--border-color, #484e5b); transition: border-color .15s, background .15s, color .15s; }
      .vos-remote-recommend-toggle-button:hover { border-color: #d69e2e; background: rgba(214, 158, 46, .12); color: #f6d365; }
      .vos-remote-recommend-toggle-button:focus-visible { outline: 2px solid #f6d365; outline-offset: 1px; }
      .vos-remote-recommend-empty { margin: 0; opacity: .7; font-size: 12px; }
      .vos-remote-recommend-card { display: flex; flex-direction: column; gap: 3px; text-align: left;
        padding: 9px 11px; border-radius: 8px; cursor: pointer; color: var(--fg-color, #e5e5e5);
        background: var(--comfy-menu-secondary-bg, var(--comfy-menu-bg, #22242b));
        border: 1px solid var(--border-color, #484e5b); transition: border-color .15s, background .15s; }
      .vos-remote-recommend-card:hover { border-color: #d69e2e; background: rgba(214, 158, 46, .07); }
      .vos-remote-recommend-card:focus-visible { outline: 2px solid #f6d365; outline-offset: 1px; }
      .vos-remote-recommend-card strong { font-size: 12px; font-weight: 600; color: #f6d365; }
      .vos-remote-recommend-card span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
      .vos-remote-recommend-card small { opacity: .7; }
      .vos-remote-side-summary { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; min-width: 0; }
      .vos-remote-side-summary .vos-badge { max-width: 100%; }
      .vos-compute section.vos-remote-section-green {
        border-color: color-mix(in srgb, #6bd06b 35%, var(--vos-border));
        background: color-mix(in srgb, #6bd06b 5%, var(--vos-surface)); }
      .vos-compute section.vos-remote-section-green .vos-section-icon,
      .vos-compute section.vos-remote-section-green .vos-section-label { color: #6bd06b; }
      .vos-compute section.vos-remote-section-blue {
        border-color: color-mix(in srgb, #6aa9ff 35%, var(--vos-border));
        background: color-mix(in srgb, #6aa9ff 5%, var(--vos-surface)); }
      .vos-compute section.vos-remote-section-blue .vos-section-icon,
      .vos-compute section.vos-remote-section-blue .vos-section-label { color: #8ec5ff; }
      .vos-compute section.vos-remote-section-yellow {
        border-color: color-mix(in srgb, #f0ad4e 35%, var(--vos-border));
        background: color-mix(in srgb, #f0ad4e 5%, var(--vos-surface)); }
      .vos-compute section.vos-remote-section-yellow .vos-section-icon,
      .vos-compute section.vos-remote-section-yellow .vos-section-label { color: #f6d365; }
      .vos-remote-side-link { cursor: pointer; }
      .vos-remote-side-link:focus-visible { outline: 2px solid var(--primary, #3b82f6); outline-offset: 1px; }
      .vos-remote-side-link:hover .vos-item-title { color: var(--vos-text); }
  `
  document.head.append(element)
}
