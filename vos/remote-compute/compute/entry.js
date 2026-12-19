import { t } from './i18n.js'
import { installComputeStyle } from './styles.js'
import { buildPanel } from './controller.js'
import { sidebarTabStore } from './tabs.js'

let panel

  function draw(root) {
    if (!panel) panel = buildPanel()
    root.replaceChildren(panel.element)
    panel.load()
    panel.showTab()
  }

  async function start() {
    for (let i = 0; i < 120; i++) {
      const manager = window.comfyAPI?.app?.app?.extensionManager
      if (manager?.registerSidebarTab) {
        const tab = {
          id: 'vos-compute',
          icon: 'pi pi-cloud-upload',
          title: t('title'),
          tooltip: t('title'),
          type: 'custom',
          render: draw
        }
        const tabs = sidebarTabStore()
        if (tabs?.registerSidebarTab) tabs.registerSidebarTab(tab, { prepend: true })
        else manager.registerSidebarTab(tab)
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
