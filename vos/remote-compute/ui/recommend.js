import { t } from '../i18n.js'
import { state } from '../state.js'
import { app, graph, graphNode, nodesBounds } from '../canvas.js'
import { selectCandidate, toggleRecommendMarkers } from '../actions.js'
import { placePopover } from './popover.js'

export function drawRecommendations(ctx) {
  if (!state.recommendVisible || !state.recommendations.length || !ctx) return
  const canvas = app()?.canvas
  if (canvas?.graph && canvas.graph !== graph()) return
  const scale = canvas?.ds?.scale || 1
  const lineWidth = 2 / scale
  for (const candidate of state.recommendations) {
    const nodes = candidate.ids.map(graphNode).filter(Boolean)
    const bounds = nodesBounds(nodes)
    if (!bounds) continue
    const pad = 16
    const x = bounds.minX - pad
    const y = bounds.minY - pad
    const width = bounds.maxX - bounds.minX + pad * 2
    const height = bounds.maxY - bounds.minY + pad * 2
    const active = state.recommendHoverKey === candidate.key
    ctx.save()
    ctx.beginPath()
    if (typeof ctx.roundRect === 'function') ctx.roundRect(x, y, width, height, 10)
    else ctx.rect(x, y, width, height)
    ctx.fillStyle = active ? 'rgba(214, 158, 46, 0.12)' : 'rgba(214, 158, 46, 0.04)'
    ctx.fill()
    ctx.setLineDash([8 / scale, 6 / scale])
    ctx.lineWidth = lineWidth
    ctx.strokeStyle = active ? '#f6d365' : '#d69e2e'
    ctx.stroke()
    const label = `${t('recommendTitle')} · ${candidate.ids.length} ${t('recommendNodes')}`
    ctx.font = '11px sans-serif'
    const textWidth = ctx.measureText ? ctx.measureText(label).width : label.length * 6
    const pillWidth = Math.min(textWidth + 16, width)
    const pillHeight = 18
    const pillY = y - pillHeight - 2
    ctx.beginPath()
    if (typeof ctx.roundRect === 'function') ctx.roundRect(x, pillY, pillWidth, pillHeight, 6)
    else ctx.rect(x, pillY, pillWidth, pillHeight)
    ctx.fillStyle = active ? '#f6d365' : '#8a6a12'
    ctx.fill()
    ctx.fillStyle = active ? '#22242b' : '#fff'
    ctx.textBaseline = 'middle'
    ctx.textAlign = 'left'
    ctx.fillText(label, x + 8, pillY + pillHeight / 2 + 1)
    ctx.restore()
  }
}

function ensureRecommendUI() {
  if (state.recommendPanel) return
  state.recommendPanel = document.createElement('div')
  state.recommendPanel.className = 'vos-remote-popover vos-remote-recommend-panel'
  for (const type of ['pointerdown', 'mousedown', 'click']) {
    state.recommendPanel.addEventListener(type, (event) => event.stopPropagation())
  }
  document.body.append(state.recommendPanel)
}

function buildRecommendHeader() {
  const header = document.createElement('div')
  header.className = 'vos-remote-recommend-header'
  const heading = document.createElement('div')
  heading.className = 'vos-remote-recommend-heading'
  const icon = document.createElement('i')
  icon.className = 'icon-[lucide--sparkles] vos-remote-recommend-heading-icon'
  const title = document.createElement('strong')
  title.textContent = t('recommendTitle')
  const count = document.createElement('span')
  count.className = 'vos-remote-recommend-count'
  count.textContent = String(state.recommendations.length)
  heading.append(icon, title, count)
  const toggle = document.createElement('button')
  toggle.type = 'button'
  toggle.className = 'vos-remote-recommend-toggle-button'
  const toggleIcon = document.createElement('i')
  toggleIcon.className = state.recommendVisible ? 'icon-[lucide--eye-off]' : 'icon-[lucide--eye]'
  const toggleLabel = document.createElement('span')
  toggleLabel.textContent = state.recommendVisible ? t('recommendHide') : t('recommendShow')
  toggle.title = toggleLabel.textContent
  toggle.setAttribute('aria-label', toggleLabel.textContent)
  toggle.append(toggleIcon, toggleLabel)
  toggle.addEventListener('click', (event) => {
    event.preventDefault()
    event.stopPropagation()
    toggleRecommendMarkers()
  })
  header.append(heading, toggle)
  return header
}

export function renderRecommendUI() {
  if (state.popoverMode !== 'recommend') {
    if (state.recommendPanel) {
      state.recommendPanel.classList.remove('visible')
      if (state.recommendPanel.children.length) state.recommendPanel.replaceChildren()
    }
    state.recommendPanelKey = ''
    return
  }
  ensureRecommendUI()
  state.recommendPanel.classList.add('visible')
  const key = state.recommendations.length
    ? `${state.recommendVisible}|` + state.recommendations.map((candidate) => candidate.key).join('|')
    : `empty|${state.recommendVisible}`
  let rebuilt = false
  if (key !== state.recommendPanelKey) {
    state.recommendPanelKey = key
    rebuilt = true
    const header = buildRecommendHeader()
    if (!state.recommendations.length) {
      const empty = document.createElement('p')
      empty.className = 'vos-remote-recommend-empty'
      empty.textContent = t('recommendEmpty')
      state.recommendPanel.replaceChildren(header, empty)
    } else {
      const cards = state.recommendations.map((candidate, index) => {
        const card = document.createElement('button')
        card.type = 'button'
        card.className = 'vos-remote-recommend-card'
        const cardTitle = document.createElement('strong')
        cardTitle.textContent = `${t('recommendCard')} ${index + 1} · ${candidate.ids.length} ${t('recommendNodes')}`
        const summary = document.createElement('span')
        summary.textContent = candidate.summary
        const detail = document.createElement('small')
        detail.textContent = candidate.detail
        card.append(cardTitle, summary, detail)
        card.addEventListener('click', (event) => {
          event.preventDefault()
          event.stopPropagation()
          selectCandidate(candidate)
        })
        card.addEventListener('mouseenter', () => {
          state.recommendHoverKey = candidate.key
          app()?.canvas?.setDirty?.(true, true)
        })
        card.addEventListener('mouseleave', () => {
          if (state.recommendHoverKey !== candidate.key) return
          state.recommendHoverKey = ''
          app()?.canvas?.setDirty?.(true, true)
        })
        return card
      })
      state.recommendPanel.replaceChildren(header, ...cards)
    }
  }
  placePopover(state.recommendPanel, rebuilt)
}
