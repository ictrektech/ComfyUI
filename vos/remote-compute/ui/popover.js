import { state, updateOverlay } from '../state.js'
import { app, graphNode, nodesBounds } from '../canvas.js'
import { selectionContext } from '../selection/regions.js'

export function placePopover(element, measure = false) {
  const canvas = app()?.canvas
  const nodes = selectionContext(canvas).ids.map(graphNode).filter(Boolean)
  const bounds = nodesBounds(nodes)
  const rect = canvas?.canvas?.getBoundingClientRect?.()
  if (!bounds || !rect) return
  if (measure || !element.__vosPopoverSize) {
    element.__vosPopoverSize = {
      width: element.offsetWidth || 320,
      height: element.offsetHeight || 60
    }
  }
  const scale = canvas.ds?.scale || 1
  const offset = canvas.ds?.offset || [0, 0]
  const left = rect.left + (bounds.minX + offset[0]) * scale
  const right = rect.left + (bounds.maxX + offset[0]) * scale
  const top = rect.top + (bounds.minY + offset[1]) * scale
  const bottom = rect.top + (bounds.maxY + offset[1]) * scale
  const viewportWidth = window.innerWidth || 1200
  const viewportHeight = window.innerHeight || 800
  const { width, height } = element.__vosPopoverSize
  const margin = 8
  const x = Math.min(Math.max((left + right) / 2 - width / 2, margin), Math.max(margin, viewportWidth - width - margin))
  let y = bottom + 12
  if (y + height > viewportHeight - margin) y = Math.max(margin, top - height - 56)
  y = Math.min(y, Math.max(margin, viewportHeight - height - margin))
  element.style.left = `${x}px`
  element.style.top = `${y}px`
}

export function closePopover() {
  if (!state.popoverMode) return
  state.popoverMode = null
  state.toolbarKey = ''
  state.recommendPanelKey = ''
  updateOverlay()
}

export function togglePopover(mode) {
  state.popoverMode = state.popoverMode === mode ? null : mode
  state.toolbarKey = ''
  state.recommendPanelKey = ''
  updateOverlay()
}

export function hookPopoverDismiss() {
  if (state.popoverDismissHooked) return
  state.popoverDismissHooked = true
  if (typeof document.addEventListener !== 'function') return
  document.addEventListener('pointerdown', (event) => {
    if (!state.popoverMode) return
    const target = event.target
    if (state.toolbar?.contains?.(target)) return
    if (state.recommendPanel?.contains?.(target)) return
    if (target?.closest?.('.selection-toolbox')) return
    closePopover()
  }, true)
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && state.popoverMode) closePopover()
  }, true)
}
