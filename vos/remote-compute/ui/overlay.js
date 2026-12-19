import { state, setOverlayUpdater } from '../state.js'
import { app } from '../canvas.js'
import { computeRecommendations } from '../actions.js'
import { loadRegions, syncNativeGroups } from '../selection/regions.js'
import { renderToolbar } from './toolbar.js'
import { renderRecommendUI } from './recommend.js'
import { renderSidebar } from './sidebar.js'

export function updateOverlay() {
  loadRegions()
  syncNativeGroups()
  if (state.recommendDirty) {
    state.recommendDirty = false
    computeRecommendations()
    app()?.canvas?.setDirty?.(true, true)
  }
  renderToolbar()
  renderRecommendUI()
  renderSidebar()
}

setOverlayUpdater(updateOverlay)
