import { isChinese, t } from '../i18n.js'
import { state, updateOverlay } from '../state.js'
import { app, executableNodes, graphData, selectedNodes } from '../canvas.js'
import { selectNodeIds } from '../actions.js'
import { selectionDetails } from '../selection/details.js'
import { analyzeGroup, completeGroup } from '../selection/model.js'
import {
  findRegionForSelection, newRegionId, nextRegionColor, persistRegions,
  removeRegion, selectionContext, updateRegionPlacement
} from '../selection/regions.js'
import { failure } from './dialog.js'
import { placePopover } from './popover.js'

function ensureToolbar() {
  if (state.toolbar) return state.toolbar
  const toolbar = state.toolbar = document.createElement('div')
  toolbar.className = 'vos-remote-popover vos-remote-toolbar'
  const count = document.createElement('span')
  const label = document.createElement('label')
  const labelText = document.createElement('span')
  labelText.textContent = t('toolbarRunOn')
  const select = document.createElement('select')
  select.setAttribute('aria-label', t('toolbarRunOn'))
  const hint = document.createElement('span')
  hint.className = 'vos-remote-hint'
  const complete = document.createElement('button')
  complete.type = 'button'
  complete.textContent = t('completeSelection')
  complete.hidden = true
  const clear = document.createElement('button')
  clear.type = 'button'
  clear.textContent = t('toolbarClear')
  label.append(labelText, select)
  toolbar.append(count, label, hint, complete, clear)
  toolbar.vosCount = count
  toolbar.vosSelect = select
  toolbar.vosHint = hint
  toolbar.vosComplete = complete
  toolbar.vosClear = clear
  for (const type of ['pointerdown', 'mousedown', 'click']) {
    toolbar.addEventListener(type, (event) => event.stopPropagation())
  }
  select.addEventListener('change', () => {
    const canvas = app()?.canvas
    const context = selectionContext(canvas)
    const ids = context.ids
    if (!ids.length) return
    const info = context.groupRegion
      ? { state: 'region', region: context.groupRegion } : findRegionForSelection(ids)
    if (info.state === 'mixed' || info.state === 'none') return
    if (info.state === 'new' && !analyzeGroup(ids, graphData()).valid) return
    const placement = state.placements.find((entry) => entry.deployment_id === select.value) || null
    try {
      if (info.state === 'region') {
        if (placement) updateRegionPlacement(info.region, placement)
        else removeRegion(info.region.id)
        persistRegions()
      } else if (placement) {
        state.regions.push({
          id: newRegionId(), nodes: ids, deployment_id: placement.deployment_id,
          label: placement.label, color: nextRegionColor()
        })
        persistRegions()
      }
    } catch (error) {
      failure(t('failedTitle'), error?.message || String(error))
    }
    state.toolbarKey = ''
    updateOverlay()
  })
  complete.addEventListener('click', () => {
    const canvas = app()?.canvas
    const ids = executableNodes(selectedNodes(canvas)).map((node) => node.id)
    const completion = completeGroup(ids, graphData())
    if (!completion) return
    selectNodeIds(completion.ids, true)
  })
  clear.addEventListener('click', () => {
    const canvas = app()?.canvas
    const context = selectionContext(canvas)
    const info = context.groupRegion
      ? { state: 'region', region: context.groupRegion }
      : findRegionForSelection(context.ids)
    if (info.state !== 'region') return
    removeRegion(info.region.id)
    persistRegions()
    state.toolbarKey = ''
    updateOverlay()
  })
  document.body.append(toolbar)
  return toolbar
}

export function renderToolbar() {
  if (state.popoverMode !== 'remote') {
    if (state.toolbar) state.toolbar.classList.remove('visible')
    return
  }
  const canvas = app()?.canvas
  const details = selectionDetails(canvas)
  const { ids, info, analysis, completion } = details
  if (!ids.length) {
    state.popoverMode = null
    if (state.toolbar) state.toolbar.classList.remove('visible')
    state.toolbarKey = ''
    return
  }
  const toolbar = ensureToolbar()
  const key = ids.join(',') + '|' + info.state + '|' + (info.region?.id || '') + '|'
    + (info.region?.deployment_id || '') + '|' + (info.region?.label || '') + '|'
    + state.placements.map((placement) => placement.deployment_id + ':' + placement.label).join(',') + '|'
    + (analysis ? `${analysis.valid}:${analysis.error}:${analysis.inputs}:${analysis.outputs}` : '') + '|'
    + (completion ? completion.ids.slice().sort().join(',') : '')
  if (key === state.toolbarKey) {
    toolbar.classList.add('visible')
    placePopover(toolbar, false)
    return
  }
  state.toolbarKey = key
  toolbar.classList.add('visible')
  toolbar.vosCount.textContent = isChinese() ? `已选 ${ids.length} 个节点` : `${ids.length} nodes selected`
  const options = []
  const none = document.createElement('option')
  none.value = ''
  none.textContent = t('toolbarNone')
  options.push(none)
  for (const placement of state.placements) {
    const option = document.createElement('option')
    option.value = placement.deployment_id
    option.textContent = placement.label
    options.push(option)
  }
  if (info.region?.deployment_id && !state.placements.some((p) => p.deployment_id === info.region.deployment_id)) {
    const option = document.createElement('option')
    option.value = info.region.deployment_id
    option.textContent = `${info.region.label || info.region.deployment_id} (${t('toolbarMissing')})`
    options.push(option)
  }
  toolbar.vosSelect.replaceChildren(...options)
  toolbar.vosComplete.hidden = !completion
  toolbar.vosComplete.disabled = !completion
  if (completion) {
    toolbar.vosComplete.title = isChinese()
      ? `补全为 ${completion.ids.length} 个节点的选区`
      : `Complete selection to ${completion.ids.length} nodes`
  }
  if (info.state === 'mixed') {
    toolbar.vosSelect.disabled = true
    toolbar.vosSelect.value = ''
    toolbar.vosHint.textContent = t('mixedRegion')
    toolbar.vosClear.disabled = true
  } else if (info.state === 'new' && analysis && !analysis.valid) {
    toolbar.vosSelect.disabled = true
    toolbar.vosSelect.value = ''
    toolbar.vosHint.textContent = analysis.error
    toolbar.vosHint.title = analysis.error
    toolbar.vosClear.disabled = true
  } else {
    toolbar.vosSelect.disabled = false
    toolbar.vosSelect.value = info.region?.deployment_id || ''
    if (info.state === 'new') {
      const counts = isChinese()
        ? `${analysis.inputs} 输入 / ${analysis.outputs} 输出`
        : `${analysis.inputs} in / ${analysis.outputs} out`
      toolbar.vosHint.textContent = `${t('toolbarUnbound')} · ${t('toolbarValid')} · ${counts}`
    } else {
      toolbar.vosHint.textContent = ''
    }
    toolbar.vosHint.title = toolbar.vosHint.textContent
    toolbar.vosClear.disabled = info.state !== 'region'
  }
  placePopover(toolbar, true)
}
