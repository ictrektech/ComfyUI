import { REGION_COLORS } from '../constants.js'
import { t } from '../i18n.js'
import { state, updateOverlay } from '../state.js'
import { app, executableNodes, graph, graphNode, selectedNodes } from '../canvas.js'
import { isOutputNode } from './model.js'

export function newRegionId(existing = state.regions) {
  let id
  do {
    id = 'region_' + (++state.regionSeq)
  } while (existing.some((region) => region.id === id))
  return id
}

export function nextRegionColor() {
  const used = new Set(state.regions.map((region) => region.color))
  return REGION_COLORS.find((color) => !used.has(color)) || REGION_COLORS[state.regions.length % REGION_COLORS.length]
}

export function normalizeRegions(raw) {
  if (!Array.isArray(raw)) return []
  const seen = new Set()
  const result = []
  for (const entry of raw) {
    if (!entry || typeof entry !== 'object' || !Array.isArray(entry.nodes)) continue
    const nodes = []
    for (const value of entry.nodes) {
      const id = String(value)
      if (seen.has(id) || !graphNode(id) || isOutputNode(graphNode(id))) continue
      seen.add(id)
      nodes.push(id)
    }
    if (!nodes.length) continue
    const id = typeof entry.id === 'string' && entry.id && !result.some((region) => region.id === entry.id)
      ? entry.id : newRegionId(result)
    result.push({
      id,
      nodes,
      deployment_id: typeof entry.deployment_id === 'string' ? entry.deployment_id : '',
      label: typeof entry.label === 'string' ? entry.label : '',
      color: typeof entry.color === 'string' && entry.color
        ? entry.color : REGION_COLORS[result.length % REGION_COLORS.length]
    })
  }
  return result
}

function graphGroups(currentGraph) {
  if (Array.isArray(currentGraph?._groups)) return currentGraph._groups
  if (Array.isArray(currentGraph?.groups)) return currentGraph.groups
  const groups = currentGraph?.groups
  return groups && typeof groups[Symbol.iterator] === 'function' ? [...groups] : []
}

function graphAddGroup(currentGraph, group) {
  if (typeof currentGraph.add === 'function') {
    currentGraph.add(group)
    return
  }
  currentGraph._groups = currentGraph._groups || []
  currentGraph._groups.push(group)
  group.graph = currentGraph
}

function graphRemoveGroup(currentGraph, group) {
  if (typeof currentGraph.remove === 'function') currentGraph.remove(group)
  else if (Array.isArray(currentGraph._groups)) {
    currentGraph._groups = currentGraph._groups.filter((entry) => entry !== group)
  }
}

function regionFitKey(region) {
  return region.nodes.slice().sort().join(',')
}

export function regionGroupTitle(region) {
  const placement = state.placements.find((entry) => entry.deployment_id === region.deployment_id)
  const label = placement?.label || region.label || t('toolbarUnbound')
  return `${t('toolbarRegion')} · ${label}`
}

export function regionPlacementLabel(region) {
  const placement = state.placements.find((entry) => entry.deployment_id === region.deployment_id)
  if (placement) return placement.label
  if (region.deployment_id) {
    return `${region.label || region.deployment_id} (${t('toolbarMissing')})`
  }
  return t('toolbarUnbound')
}

function selectedRemoteRegion(canvas) {
  const items = canvas?.selectedItems ? [...canvas.selectedItems] : []
  for (const item of items) {
    const id = item?.flags?.vosRemoteRegionId
    if (typeof id !== 'string') continue
    const region = state.regions.find((entry) => entry.id === id)
    if (region) return region
  }
  return null
}

export function selectionContext(canvas) {
  const ids = executableNodes(selectedNodes(canvas)).map((node) => node.id)
  if (ids.length) return { ids, groupRegion: null }
  const region = selectedRemoteRegion(canvas)
  return region ? { ids: [...region.nodes], groupRegion: region } : { ids: [], groupRegion: null }
}

export function syncNativeGroups() {
  const currentGraph = graph()
  const Group = window.LGraphGroup
  if (!currentGraph || !Group || state.nativeSyncRunning) return
  state.nativeSyncRunning = true
  try {
    const groups = graphGroups(currentGraph)
    const groupSet = new Set(groups)
    const byId = new Map()
    for (const group of groups) {
      const id = group?.flags?.vosRemoteRegionId
      if (typeof id === 'string' && id) byId.set(id, group)
    }
    let regionsChanged = false
    for (const [id, group] of [...state.nativeRegionGroups]) {
      if (!state.regions.some((region) => region.id === id)) continue
      if (groupSet.has(group) || byId.has(id)) continue
      state.regions = state.regions.filter((region) => region.id !== id)
      regionsChanged = true
    }
    let changed = false
    for (const [id, group] of [...state.nativeRegionGroups]) {
      if (state.regions.some((region) => region.id === id)) continue
      if (groupSet.has(group)) {
        graphRemoveGroup(currentGraph, group)
        changed = true
      }
      state.nativeRegionGroups.delete(id)
      state.nativeGroupFits.delete(id)
    }
    for (const region of state.regions) {
      const nodes = region.nodes.map(graphNode).filter(Boolean)
      if (!nodes.length) continue
      let group = byId.get(region.id) || null
      if (group && !groupSet.has(group)) group = null
      if (!group) {
        const tracked = state.nativeRegionGroups.get(region.id)
        if (tracked && groupSet.has(tracked)) group = tracked
      }
      if (!group) {
        group = new Group()
        if (!group.flags) group.flags = {}
        group.flags.vosRemoteRegionId = region.id
        group.title = regionGroupTitle(region)
        if (region.color) group.color = region.color
        if (typeof group.resizeTo === 'function') group.resizeTo(nodes, 20)
        graphAddGroup(currentGraph, group)
        if (typeof group.recomputeInsideNodes === 'function') group.recomputeInsideNodes()
        state.nativeRegionGroups.set(region.id, group)
        state.nativeGroupFits.set(region.id, regionFitKey(region))
        changed = true
        continue
      }
      if (!group.flags) group.flags = { vosRemoteRegionId: region.id }
      else if (group.flags.vosRemoteRegionId !== region.id) {
        group.flags.vosRemoteRegionId = region.id
        changed = true
      }
      const title = regionGroupTitle(region)
      if (group.title !== title) {
        group.title = title
        changed = true
      }
      const fitKey = regionFitKey(region)
      const previousFit = state.nativeGroupFits.get(region.id)
      if (previousFit === undefined) {
        state.nativeGroupFits.set(region.id, fitKey)
      } else if (previousFit !== fitKey) {
        if (typeof group.resizeTo === 'function') group.resizeTo(nodes, 20)
        if (typeof group.recomputeInsideNodes === 'function') group.recomputeInsideNodes()
        state.nativeGroupFits.set(region.id, fitKey)
        changed = true
      }
      state.nativeRegionGroups.set(region.id, group)
    }
    if (changed) {
      app()?.canvas?.setDirty?.(true, true)
      currentGraph.change?.()
      const tracker = app()?.extensionManager?.workflow?.activeWorkflow?.changeTracker
      tracker?.captureCanvasState?.()
    }
    if (regionsChanged) persistRegions()
  } finally {
    state.nativeSyncRunning = false
  }
}

export function loadRegions(force = false) {
  const currentGraph = graph()
  if (!currentGraph || (!force && currentGraph === state.loadedGraph)) return
  if (currentGraph !== state.loadedGraph) {
    state.nativeRegionGroups.clear()
    state.nativeGroupFits.clear()
  }
  state.loadedGraph = currentGraph
  state.regions = normalizeRegions(currentGraph.extra?.vosRemoteRegions)
  state.toolbarKey = ''
  state.recommendDirty = true
}

export function persistRegions() {
  const currentGraph = graph()
  if (!currentGraph) return
  currentGraph.extra = {
    ...(currentGraph.extra || {}),
    vosRemoteRegions: state.regions.map((region) => ({
      id: region.id,
      nodes: [...region.nodes],
      deployment_id: region.deployment_id,
      label: region.label,
      color: region.color
    }))
  }
  currentGraph.change?.()
  app()?.canvas?.setDirty?.(true, true)
  const tracker = app()?.extensionManager?.workflow?.activeWorkflow?.changeTracker
  tracker?.captureCanvasState?.()
  state.recommendDirty = true
}

export function findRegionForSelection(ids) {
  if (!ids.length) return { state: 'none', region: null }
  const touched = state.regions.filter((region) => region.nodes.some((id) => ids.includes(id)))
  if (!touched.length) return { state: 'new', region: null }
  if (touched.length > 1) return { state: 'mixed', region: null }
  const region = touched[0]
  if (!ids.every((id) => region.nodes.includes(id))) return { state: 'mixed', region: null }
  return { state: 'region', region }
}

export function removeRegion(regionId) {
  state.regions = state.regions.filter((region) => region.id !== regionId)
}

export function updateRegionPlacement(region, placement) {
  region.deployment_id = placement.deployment_id
  region.label = placement.label
}

export function assignSelection(nodes, placement) {
  const ids = executableNodes(nodes).map((node) => node.id)
  if (!ids.length) throw new Error(t('emptySelection'))
  const info = findRegionForSelection(ids)
  if (info.state === 'mixed') throw new Error(t('mixedRegion'))
  if (info.state === 'region') {
    if (placement) updateRegionPlacement(info.region, placement)
    else removeRegion(info.region.id)
  } else if (placement) {
    state.regions.push({
      id: newRegionId(),
      nodes: ids,
      deployment_id: placement.deployment_id,
      label: placement.label,
      color: nextRegionColor()
    })
  }
  persistRegions()
  state.toolbarKey = ''
  updateOverlay()
}
