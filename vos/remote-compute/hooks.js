import { state, scheduleOverlay } from './state.js'
import { app } from './canvas.js'
import { drawRecommendations } from './ui/recommend.js'

export function hookCanvas() {
  const canvas = app()?.canvas
  if (!canvas || canvas.__vosRemoteHooked) return !!canvas
  canvas.__vosRemoteHooked = true
  const previousSelection = canvas.onSelectionChange
  canvas.onSelectionChange = function (...args) {
    const result = previousSelection?.apply(this, args)
    if (state.popoverMode && !state.preservePopoverOnSelection) state.popoverMode = null
    state.toolbarKey = ''
    state.recommendPanelKey = ''
    scheduleOverlay()
    return result
  }
  const previousRender = canvas.onRender
  canvas.onRender = function (...args) {
    const result = previousRender?.apply(this, args)
    scheduleOverlay()
    return result
  }
  const previousDrawBackground = canvas.onDrawBackground
  canvas.onDrawBackground = function (ctx, area) {
    const result = previousDrawBackground?.apply(this, arguments)
    drawRecommendations(ctx)
    return result
  }
  scheduleOverlay()
  return true
}

export function hookCanvasWithRetry() {
  if (hookCanvas()) return
  let tries = 0
  const poll = setInterval(() => {
    if (hookCanvas() || ++tries > 120) clearInterval(poll)
  }, 250)
}

export function hookGraphEvents() {
  if (state.graphHooked) return true
  const api = window.comfyAPI?.api?.api
  if (!api?.addEventListener) return false
  api.addEventListener('graphChanged', () => {
    state.recommendDirty = true
    state.toolbarKey = ''
    scheduleOverlay()
  })
  state.graphHooked = true
  return true
}
