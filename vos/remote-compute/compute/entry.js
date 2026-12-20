import { t } from './i18n.js'
import { onLocaleChange } from '../i18n.js'
import { installComputeStyle } from './styles.js'
import { buildPanel } from './controller.js'
import { sidebarTabStore } from './tabs.js'

let panel
let rootElement
let tab

  function draw(root, activeTab) {
    rootElement = root
    if (!panel) panel = buildPanel()
    root.replaceChildren(panel.element)
    panel.load()
    panel.showTab(activeTab ?? panel.getActiveTab?.())
  }

  function refreshTabLabels() {
    const title = t('title')
    if (tab) {
      tab.title = title
      tab.tooltip = title
      tab.label = title
    }
    const tabs = sidebarTabStore()
    const stored = tabs?.sidebarTabs?.find?.((entry) => entry.id === 'vos-compute')
    if (stored && stored !== tab) {
      stored.title = title
      stored.tooltip = title
      stored.label = title
    }
  }

  function refreshLocale() {
    refreshTabLabels()
    if (rootElement?.isConnected) {
      const activeTab = panel?.getActiveTab?.()
      panel = null
      draw(rootElement, activeTab)
    }
  }

  async function start() {
    for (let i = 0; i < 120; i++) {
      const manager = window.comfyAPI?.app?.app?.extensionManager
      if (manager?.registerSidebarTab) {
        tab = {
          id: 'vos-compute',
          icon: 'pi pi-cloud-upload',
          title: t('title'),
          tooltip: t('title'),
          label: t('title'),
          type: 'custom',
          render: draw
        }
        const tabs = sidebarTabStore()
        if (tabs?.registerSidebarTab) tabs.registerSidebarTab(tab, { prepend: true })
        else manager.registerSidebarTab(tab)
        onLocaleChange(refreshLocale)
        return
      }
      await new Promise((resolve) => setTimeout(resolve, 250))
    }
    console.warn('VOS compute sidebar tab is unavailable', {
      comfyAPI: window.comfyAPI,
      manager: window.comfyAPI?.app?.app?.extensionManager
    })
  }


installComputeStyle()
start()
