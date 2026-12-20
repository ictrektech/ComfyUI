// The sidebar tab store, reached through extensionManager. Its registerSidebarTab takes the tab
  // options; extensionManager.registerSidebarTab forwards only the tab and drops them.
export function sidebarTabStore() {
    const exposed = window.comfyAPI?.app?.app?.extensionManager?.sidebarTab
    return typeof exposed?.toggleSidebarTab === 'function' ? exposed : exposed?.value
  }
