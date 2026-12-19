import { isChinese, t } from '../i18n.js'
import { state } from '../state.js'
import { app, graphNode } from '../canvas.js'
import {
  computeRecommendations, refreshPlacements, selectNodeIds,
  applyCurrentPlacement, rebindRegion, removeSavedRegion, focusRegion,
  selectCandidate, toggleRecommendMarkers, selectionDetails
} from '../actions.js'
import {
  loadRegions, regionGroupTitle, regionPlacementLabel
} from '../selection/regions.js'

function sideIcon(className, iconName) {
  const icon = document.createElement('i')
  icon.className = `${className} icon-[lucide--${iconName}]`
  icon.setAttribute('aria-hidden', 'true')
  return icon
}

function sideBadge(text, tone = '', isState = false) {
  const badge = document.createElement('span')
  badge.className = 'vos-badge' + (isState ? ' vos-state' : '') + (tone ? ` vos-tone-${tone}` : '')
  badge.textContent = text
  badge.title = text
  return badge
}

function sideSection(title, iconName, count, tone = '') {
  const box = document.createElement('section')
  if (tone) box.className = `vos-remote-section-${tone}`
  const heading = document.createElement('h3')
  const group = document.createElement('span')
  group.className = 'vos-section-title'
  group.append(sideIcon('vos-section-icon', iconName))
  const label = document.createElement('span')
  label.className = 'vos-section-label'
  label.textContent = title
  group.append(label)
  if (count) group.append(sideBadge(String(count)))
  heading.append(group)
  box.append(heading)
  return { box, heading, group }
}

function sideButton(className, iconName, label, onClick) {
  const button = document.createElement('button')
  button.type = 'button'
  if (className) button.className = className
  const text = document.createElement('span')
  text.textContent = label
  button.append(sideIcon('vos-icon', iconName), text)
  button.title = label
  button.setAttribute('aria-label', label)
  if (onClick) button.onclick = onClick
  return button
}

function sideDetail(text, title = text) {
  const detail = document.createElement('div')
  detail.className = 'vos-item-detail'
  detail.textContent = text
  detail.title = title
  return detail
}

function sideEmpty(text) {
  const empty = document.createElement('div')
  empty.className = 'vos-empty'
  empty.textContent = text
  return empty
}

function sideSelect(labelText, options, value, disabled, onChange) {
  const label = document.createElement('label')
  label.textContent = labelText
  const select = document.createElement('select')
  select.setAttribute('aria-label', labelText)
  for (const [optionValue, text] of options) {
    const option = document.createElement('option')
    option.value = optionValue
    option.textContent = text
    select.append(option)
  }
  select.value = value
  select.disabled = !!disabled
  if (onChange) select.addEventListener('change', () => onChange(select.value))
  label.append(select)
  return label
}

function placementOptions(includeNone, current) {
  const options = []
  if (includeNone) options.push(['', t('toolbarNone')])
  for (const placement of state.placements) {
    options.push([placement.deployment_id, placement.label])
  }
  if (current?.deployment_id && !state.placements.some((entry) => entry.deployment_id === current.deployment_id)) {
    options.push([current.deployment_id,
      `${current.label || current.deployment_id} (${t('toolbarMissing')})`])
  }
  return options
}

function sidebarKeyFor(details) {
  const info = details.info
  return [
    details.ids.join(','),
    info?.state || 'none',
    info?.region?.id || '',
    info?.region?.deployment_id || '',
    info?.region?.label || '',
    details.analysis
      ? `${details.analysis.valid}|${details.analysis.error || ''}|${details.analysis.inputs}|${details.analysis.outputs}`
      : '',
    details.completion ? details.completion.ids.slice().sort().join(',') : '',
    state.placements.map((entry) => `${entry.deployment_id}:${entry.label}`).join('|'),
    state.regions.map((region) => `${region.id}:${region.nodes.join(',')}:${region.deployment_id}:${region.label}`).join('|'),
    state.recommendations.map((candidate) => `${candidate.key}:${candidate.ids.length}:${candidate.summary}:${candidate.detail}`).join('|'),
    state.recommendVisible ? '1' : '0'
  ].join('\n')
}

function renderSidebar() {
  if (!state.sidebarContainer || state.sidebarContainer.isConnected === false) return
  if (state.loadedGraph !== state.sidebarGraph) {
    state.sidebarGraph = state.loadedGraph
    state.sidebarKey = ''
  }
  const details = selectionDetails(app()?.canvas)
  const key = sidebarKeyFor(details)
  if (key === state.sidebarKey) return
  state.sidebarKey = key
  const boxes = []

  const current = sideSection(t('sidebarCurrent'), 'mouse-pointer-click', details.ids.length || null, 'green')
  if (!details.ids.length) {
    current.box.append(sideEmpty(t('sidebarNoSelection')))
  } else {
    const info = details.info
    const summary = document.createElement('div')
    summary.className = 'vos-remote-side-summary'
    let detailText = ''
    if (info.state === 'mixed') {
      summary.append(sideBadge(t('toolbarMixed'), 'danger', true))
      detailText = t('mixedRegion')
    } else if (info.state === 'new' && details.analysis && !details.analysis.valid) {
      summary.append(sideBadge(isChinese() ? '选区不合法' : 'Invalid selection', 'danger', true))
      detailText = details.analysis.error
    } else if (info.state === 'new') {
      summary.append(sideBadge(t('toolbarValid'), 'ok', true))
      detailText = isChinese()
        ? `${details.analysis.inputs} 输入 / ${details.analysis.outputs} 输出`
        : `${details.analysis.inputs} in / ${details.analysis.outputs} out`
    } else {
      const placement = state.placements.find((entry) => entry.deployment_id === info.region.deployment_id)
      if (!placement) {
        summary.append(sideBadge(t('toolbarMissing'), 'danger', true))
      } else {
        summary.append(sideBadge(t('toolbarValid'), 'ok', true))
      }
      detailText = `${t('toolbarRunOn')} ${regionPlacementLabel(info.region)}`
    }
    current.box.append(summary)
    if (detailText) current.box.append(sideDetail(detailText))
    if (info.state !== 'mixed'
      && !(info.state === 'new' && details.analysis && !details.analysis.valid)) {
      const options = placementOptions(true, info.region)
      const value = info.region?.deployment_id || ''
      current.box.append(sideSelect(t('toolbarRunOn'), options, value, false, applyCurrentPlacement))
    }
    const actions = document.createElement('div')
    actions.className = 'row'
    if (details.completion) {
      actions.append(sideButton('primary', 'check', t('completeSelection'), () => {
        selectNodeIds(details.completion.ids, true)
      }))
    }
    if (info.state === 'region') {
      actions.append(sideButton('danger', 'x', t('toolbarClear'), () => {
        removeSavedRegion(info.region)
      }))
    }
    if (actions.children.length) current.box.append(actions)
  }
  boxes.push(current.box)

  const saved = sideSection(t('sidebarRegions'), 'workflow', state.regions.length, 'blue')
  if (!state.regions.length) {
    saved.box.append(sideEmpty(t('sidebarNoRegions')))
  } else {
    const list = document.createElement('div')
    list.className = 'vos-list'
    for (const region of state.regions) {
      const card = document.createElement('div')
      card.className = 'vos-item vos-deployment vos-remote-side-region vos-remote-side-link'
      card.setAttribute('role', 'button')
      card.setAttribute('tabindex', '0')
      card.setAttribute('aria-label', t('sidebarSelect'))
      card.onclick = (event) => {
        if (event?.target?.closest?.('button, select, label, option')) return
        focusRegion(region)
      }
      card.onkeydown = (event) => {
        if (event.target !== card || (event.key !== 'Enter' && event.key !== ' ')) return
        event.preventDefault()
        focusRegion(region)
      }
      const line = document.createElement('div')
      line.className = 'vos-item-line'
      const title = regionGroupTitle(region)
      const name = document.createElement('span')
      name.className = 'vos-item-title'
      name.textContent = title
      name.title = title
      line.append(name, sideBadge(`${region.nodes.length} ${t('recommendNodes')}`))
      const nodeSummary = region.nodes.map((id) => {
        const node = graphNode(id)
        return node?.title || ('#' + id)
      }).join(' · ')
      const select = sideSelect(t('toolbarRunOn'), placementOptions(false, region),
        region.deployment_id || '', !state.placements.length, (value) => rebindRegion(region, value))
      const actions = document.createElement('div')
      actions.className = 'vos-item-actions'
      actions.append(sideButton('danger', 'trash-2', t('sidebarRemove'), () => removeSavedRegion(region)))
      card.append(line, sideDetail(nodeSummary), select, actions)
      list.append(card)
    }
    saved.box.append(list)
  }
  boxes.push(saved.box)

  const rec = sideSection(t('recommendTitle'), 'sparkles', state.recommendations.length, 'yellow')
  const toggle = sideButton('', state.recommendVisible ? 'eye-off' : 'eye',
    state.recommendVisible ? t('recommendHide') : t('recommendShow'), toggleRecommendMarkers)
  rec.heading.append(toggle)
  if (!state.recommendations.length) {
    rec.box.append(sideEmpty(t('recommendEmpty')))
  } else {
    const list = document.createElement('div')
    list.className = 'vos-list'
    state.recommendations.forEach((candidate, index) => {
      const card = document.createElement('div')
      card.className = 'vos-item vos-deployment vos-remote-side-recommend vos-remote-side-link'
      card.setAttribute('role', 'button')
      card.setAttribute('tabindex', '0')
      card.setAttribute('aria-label', t('sidebarSelect'))
      card.onclick = () => selectCandidate(candidate)
      card.onkeydown = (event) => {
        if (event.key !== 'Enter' && event.key !== ' ') return
        event.preventDefault()
        selectCandidate(candidate)
      }
      const line = document.createElement('div')
      line.className = 'vos-item-line'
      const name = document.createElement('span')
      name.className = 'vos-item-title'
      name.textContent = `${t('recommendCard')} ${index + 1} · ${candidate.ids.length} ${t('recommendNodes')}`
      name.title = name.textContent
      line.append(name)
      card.append(line, sideDetail(candidate.summary), sideDetail(candidate.detail))
      list.append(card)
    })
    rec.box.append(list)
  }
  boxes.push(rec.box)
  state.sidebarContainer.replaceChildren(...boxes)
}

export function mountSidebar(container) {
  state.sidebarContainer = container
  state.sidebarKey = ''
  state.sidebarGraph = state.loadedGraph
  loadRegions()
  if (state.recommendDirty) {
    state.recommendDirty = false
    computeRecommendations()
    app()?.canvas?.setDirty?.(true, true)
  }
  renderSidebar()
  refreshPlacements()
}

export function unmountSidebar(container) {
  if (container && state.sidebarContainer !== container) return
  state.sidebarContainer = null
  state.sidebarKey = ''
}

export { renderSidebar }
