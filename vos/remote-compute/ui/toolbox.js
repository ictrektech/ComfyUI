import { t } from '../i18n.js'
import { state } from '../state.js'

function decorateToolboxLabels() {
  if (typeof document.querySelectorAll !== 'function') return
  for (const button of document.querySelectorAll('.selection-toolbox button')) {
    const icon = button.querySelector?.('i')
    const className = String(icon?.className || '')
    const label = className.includes('lucide--server') ? t('menu')
      : className.includes('lucide--sparkles') ? t('recommendTitle') : ''
    if (!label) continue
    if (button.title !== label) button.title = label
    if (button.getAttribute?.('aria-label') !== label) button.setAttribute?.('aria-label', label)
  }
}

function scheduleToolboxLabels() {
  if (state.toolboxLabelFrame) return
  const raf = window.requestAnimationFrame || ((callback) => setTimeout(callback, 16))
  state.toolboxLabelFrame = raf(() => {
    state.toolboxLabelFrame = 0
    decorateToolboxLabels()
  })
}

export function hookToolboxLabels() {
  if (state.toolboxLabelsHooked) return
  state.toolboxLabelsHooked = true
  if (typeof document.querySelectorAll === 'function') scheduleToolboxLabels()
  if (typeof MutationObserver === 'function') {
    state.toolboxObserver = new MutationObserver(scheduleToolboxLabels)
    state.toolboxObserver.observe(document.body, { childList: true, subtree: true })
  }
}
