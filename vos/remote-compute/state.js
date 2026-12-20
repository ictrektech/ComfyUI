export const state = {
  placements: [],
  regions: [],
  loadedGraph: null,
  timer: undefined,
  registered: false,
  extension: null,
  regionSeq: 0,
  toolbarKey: '',
  toolbar: null,
  overlayFrame: 0,
  recommendations: [],
  recommendVisible: false,
  recommendDirty: true,
  recommendPanelKey: '',
  recommendPanel: null,
  recommendHoverKey: '',
  popoverMode: null,
  popoverDismissHooked: false,
  toolboxLabelsHooked: false,
  toolboxLabelFrame: 0,
  toolboxObserver: null,
  graphHooked: false,
  nativeSyncRunning: false,
  preservePopoverOnSelection: false,
  sidebarContainer: null,
  sidebarKey: '',
  sidebarGraph: null,
  nativeRegionGroups: new Map(),
  nativeGroupFits: new Map()
}

let overlayUpdater = null

export function setOverlayUpdater(updater) {
  overlayUpdater = updater
}

export function updateOverlay() {
  overlayUpdater?.()
}

export function scheduleOverlay() {
  if (state.overlayFrame) return
  const raf = window.requestAnimationFrame || ((callback) => setTimeout(callback, 16))
  state.overlayFrame = raf(() => {
    state.overlayFrame = 0
    updateOverlay()
  })
}
