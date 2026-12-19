import { t } from './i18n.js'
import { RECOMMEND_COMMAND_ID, REMOTE_COMMAND_ID, SELECTION_COMMANDS } from './constants.js'
import { state, scheduleOverlay } from './state.js'
import { app, executableNodes, graphData, selectedNodes } from './canvas.js'
import { computeRecommendations, refreshPlacements, selectCandidate, selectNodeIds } from './actions.js'
import { hookCanvasWithRetry, hookGraphEvents } from './hooks.js'
import { installQueueWrapperWithRetry, queueRemote } from './queue.js'
import { analyzeGroup, completeGroup } from './selection/model.js'
import { findRegionForSelection, loadRegions, selectionContext } from './selection/regions.js'
import { hookPopoverDismiss, togglePopover } from './ui/popover.js'
import { installRemoteStyle } from './ui/styles.js'
import { hookToolboxLabels } from './ui/toolbox.js'
import { mountSidebar, unmountSidebar } from './ui/sidebar.js'

function registerExtension() {
  const current = app()
  if (state.registered) return true
  if (!current?.registerExtension || !current?.extensionManager) return false
  try {
    current.registerExtension({
      name: 'Vos.RemoteSelection',
      commands: [
        {
          id: REMOTE_COMMAND_ID,
          icon: 'icon-[lucide--server]',
          label: t('menu'),
          tooltip: t('menu'),
          function: () => togglePopover('remote')
        },
        {
          id: RECOMMEND_COMMAND_ID,
          icon: 'icon-[lucide--sparkles]',
          label: t('recommendTitle'),
          tooltip: t('recommendTitle'),
          function: () => togglePopover('recommend')
        }
      ],
      afterConfigureGraph() {
        state.loadedGraph = null
        state.nativeRegionGroups.clear()
        state.nativeGroupFits.clear()
        state.recommendHoverKey = ''
        state.recommendVisible = false
        loadRegions(true)
        state.toolbarKey = ''
        state.recommendPanelKey = ''
        state.popoverMode = null
        scheduleOverlay()
      },
      getSelectionToolboxCommands() {
        return selectionContext(app()?.canvas).ids.length ? SELECTION_COMMANDS : []
      },
      getCanvasMenuItems(canvas) {
        const items = []
        const nodes = executableNodes(selectedNodes(canvas))
        if (nodes.length) {
          refreshPlacements()
          const options = state.placements.map((placement) => ({
            content: placement.label,
            callback: () => queueRemote(nodes, placement)
          }))
          if (!options.length) options.push({ content: t('noPlacements'), disabled: true })
          items.push({
            content: t('menu'),
            has_submenu: true,
            submenu: { options }
          })
          const context = selectionContext(canvas)
          const info = context.groupRegion
            ? { state: 'region', region: context.groupRegion } : findRegionForSelection(context.ids)
          if (info.state === 'new') {
            const data = graphData()
            if (!analyzeGroup(context.ids, data).valid) {
              const completion = completeGroup(context.ids, data)
              if (completion) {
                items.push({
                  content: t('completeSelection'),
                  callback: () => selectNodeIds(completion.ids)
                })
              }
            }
          }
        }
        if (state.recommendDirty) {
          state.recommendDirty = false
          computeRecommendations()
        }
        if (state.recommendations.length) {
          items.push({
            content: t('recommendTitle'),
            has_submenu: true,
            submenu: {
              options: state.recommendations.map((candidate, index) => ({
                content: `${t('recommendCard')} ${index + 1} · ${candidate.ids.length} ${t('recommendNodes')} · ${candidate.summary}`,
                callback: () => selectCandidate(candidate)
              }))
            }
          })
        }
        return items
      }
    })
    state.registered = true
    return true
  } catch (error) {
    console.error('VOS remote selection registration failed', error)
    return false
  }
}

function start() {
  const current = app()
  if (!current?.registerExtension || !current?.extensionManager || !registerExtension()) {
    if (!state.timer) state.timer = setInterval(start, 250)
    return
  }
  clearInterval(state.timer)
  state.timer = undefined
  installRemoteStyle()
  hookGraphEvents()
  hookPopoverDismiss()
  hookToolboxLabels()
  refreshPlacements()
  setInterval(refreshPlacements, 30000)
  installQueueWrapperWithRetry()
  hookCanvasWithRetry()
  loadRegions(true)
  scheduleOverlay()
}

window.vosRemoteSelection = {
  mount: mountSidebar,
  unmount: unmountSidebar
}

start()
