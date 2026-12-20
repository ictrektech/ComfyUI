import { t } from './i18n.js'
import { state, scheduleOverlay, updateOverlay } from './state.js'
import { app, centerNodes, graphData, graphNode } from './canvas.js'
import { fetchPlacements } from './api.js'
import { selectionDetails } from './selection/details.js'
import { recommendCandidates } from './selection/model.js'
import {
  assignSelection, persistRegions, removeRegion, updateRegionPlacement
} from './selection/regions.js'
import { failure } from './ui/dialog.js'

export { selectionDetails }

export async function refreshPlacements() {
  const rows = await fetchPlacements()
  if (rows) {
    state.placements = rows
    state.toolbarKey = ''
    scheduleOverlay()
  }
}

export function computeRecommendations(data = graphData()) {
  const occupied = new Set(state.regions.flatMap((region) => region.nodes))
  state.recommendations = recommendCandidates(data, occupied)
  if (state.recommendHoverKey && !state.recommendations.some((candidate) => candidate.key === state.recommendHoverKey)) {
    state.recommendHoverKey = ''
  }
  state.recommendPanelKey = ''
}

export function selectNodeIds(ids, preservePopover = false) {
  const nodes = ids.map(graphNode).filter(Boolean)
  if (!nodes.length) return
  const canvas = app()?.canvas
  state.preservePopoverOnSelection = preservePopover
  try {
    if (canvas?.selectItems) canvas.selectItems(nodes)
    else if (canvas) canvas.selectedItems = new Set(nodes)
  } finally {
    state.preservePopoverOnSelection = false
  }
  state.toolbarKey = ''
  scheduleOverlay()
}

export function applyCurrentPlacement(value) {
  const details = selectionDetails(app()?.canvas)
  const info = details.info
  if (!info || info.state === 'none' || info.state === 'mixed') return
  if (info.state === 'new' && !details.analysis?.valid) return
  const placement = state.placements.find((entry) => entry.deployment_id === value) || null
  if (info.state === 'new' && !placement) return
  const ids = info.state === 'region' ? info.region.nodes : details.ids
  const nodes = ids.map(graphNode).filter(Boolean)
  try {
    assignSelection(nodes, placement)
  } catch (error) {
    failure(t('failedTitle'), error?.message || String(error))
  }
}

export function rebindRegion(region, value) {
  const placement = state.placements.find((entry) => entry.deployment_id === value)
  if (!placement) return
  updateRegionPlacement(region, placement)
  persistRegions()
  state.toolbarKey = ''
  updateOverlay()
}

export function removeSavedRegion(region) {
  removeRegion(region.id)
  persistRegions()
  state.toolbarKey = ''
  updateOverlay()
}

export function focusRegion(region) {
  const nodes = region.nodes.map(graphNode).filter(Boolean)
  if (!nodes.length) return
  selectNodeIds(region.nodes)
  centerNodes(nodes)
}

export function selectCandidate(candidate) {
  const nodes = candidate.ids.map(graphNode).filter(Boolean)
  state.popoverMode = null
  state.toolbarKey = ''
  state.recommendPanelKey = ''
  selectNodeIds(candidate.ids)
  centerNodes(nodes)
}

export function toggleRecommendMarkers() {
  state.recommendVisible = !state.recommendVisible
  state.recommendHoverKey = ''
  state.recommendPanelKey = ''
  app()?.canvas?.setDirty?.(true, true)
  updateOverlay()
}
