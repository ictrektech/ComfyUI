const assert = require('assert')
const path = require('path')
const { pathToFileURL } = require('url')

global.window = global
const headChildren = []
const bodyChildren = []
function makeElement(tag) {
  const el = {
    tagName: tag.toUpperCase(),
    style: {},
    className: '',
    textContent: '',
    value: '',
    type: '',
    hidden: false,
    disabled: false,
    children: [],
    parent: null,
    isConnected: false,
    append(...nodes) {
      for (const node of nodes) {
        if (!node) continue
        if (typeof node === 'object') node.parent = this
        this.children.push(node)
      }
    },
    replaceChildren(...nodes) { this.children = []; this.append(...nodes) },
    prepend(...nodes) { this.children.unshift(...nodes) },
    setAttribute(name, value) { this[name] = value },
    addEventListener() {},
    get classList() {
      const self = this
      const names = () => self.className.split(/\s+/).filter(Boolean)
      return {
        add(name) { if (!names().includes(name)) self.className = [...names(), name].join(' ') },
        remove(name) { self.className = names().filter((entry) => entry !== name).join(' ') },
        toggle(name, force) {
          const has = names().includes(name)
          const next = force === undefined ? !has : !!force
          if (next && !has) self.className = [...names(), name].join(' ')
          if (!next && has) self.className = names().filter((entry) => entry !== name).join(' ')
        },
        contains(name) { return names().includes(name) }
      }
    }
  }
  return el
}
global.document = {
  head: { append(element) { headChildren.push(element) } },
  body: { append(element) { bodyChildren.push(element) } },
  createElement: makeElement,
  createTextNode(text) { return { textContent: text } }
}
Object.defineProperty(global, 'navigator', { value: { language: 'en-US' }, configurable: true })
const calls = []
global.fetch = async (url, options) => {
  calls.push([url, options?.method || 'GET'])
  if (url.endsWith('compute/credential')) {
    return { ok: true, status: 200, text: async () => JSON.stringify({
      configured: true, url: 'http://x/api/v1', saved_at: 1, source: 'saved'
    }) }
  }
  if (url.endsWith('compute/nodes')) {
    return { ok: true, status: 200, text: async () => JSON.stringify({
      nodes: [{ id: 1, kind: 'node', name: 'gpu', profile: 'p', image: 'img' }],
      deployments: [
        { id: 'd1', target_name: 'gpu', state: 'running', endpoint: 'http://x', last_error: '', downloads: [] },
        { id: 'd2', target_name: 'gpu2', state: 'failed', endpoint: '', last_error: 'BACKEND_FAILED', downloads: [] }
      ]
    }) }
  }
  throw new Error('unexpected fetch ' + url)
}

let registered = null
const store = {
  activeSidebarTabId: null,
  registerSidebarTab(tab) { registered = tab },
  toggleSidebarTab() {}
}
global.comfyAPI = { app: { app: { extensionManager: { sidebarTab: store, registerSidebarTab() {} } } } }
const mounts = []
const unmounts = []
window.vosRemoteSelection = {
  mount(container) { mounts.push(container) },
  unmount(container) { unmounts.push(container) }
}
;(async () => {
  await import(pathToFileURL(path.resolve(__dirname, '../../vos/remote-compute/compute.js')).href)
  for (let i = 0; i < 20 && !registered; i++) await new Promise((resolve) => setTimeout(resolve, 10))
  assert.ok(registered, 'sidebar tab registered')
  assert.equal(registered.id, 'vos-compute')
  assert.equal(registered.type, 'custom')
  assert.equal(registered.title, 'Remote compute')
  assert.equal(registered.onToggle, undefined, 'tab toggles natively without a dialog')

  const root = makeElement('div')
  registered.render(root)
  await new Promise((resolve) => setTimeout(resolve, 20))
  assert.equal(root.children.length, 1)
  const shell = root.children[0]
  assert.equal(shell.className, 'vos-compute-shell')
  assert.equal(bodyChildren.length, 0, 'no dialog appended to body')

  const header = shell.children[0]
  header.children[1].onclick()
  assert.equal(store.activeSidebarTabId, null, 'close button closes the sidebar tab')

  const tabs = shell.children[1]
  assert.equal(tabs.className, 'vos-compute-tabs')
  assert.equal(tabs.children[0].children[1].textContent, 'Node deployment')
  assert.equal(tabs.children[1].children[1].textContent, 'Remote regions')
  const deployPane = shell.children[2]
  const regionsPane = shell.children[3]
  assert.equal(deployPane.hidden, false)
  assert.equal(regionsPane.hidden, true)

  tabs.children[1].onclick()
  assert.equal(deployPane.hidden, true)
  assert.equal(regionsPane.hidden, false)
  assert.equal(mounts.length, 1)
  assert.equal(mounts[0], regionsPane)
  assert.ok(tabs.children[1].classList.contains('active'))
  tabs.children[0].onclick()
  assert.equal(deployPane.hidden, false)
  assert.equal(regionsPane.hidden, true)
  assert.equal(unmounts.at(-1), regionsPane)

  assert.deepEqual(calls.map((call) => call[1]), ['GET', 'GET'])
  const status = deployPane.children[0]
  assert.equal(status.className, 'status vos-status-ok')
  const sections = deployPane.children.filter((el) => el.tagName === 'SECTION')
  const nodes = sections[1].children[1]
  assert.equal(nodes.children[0].children[0].children[0].children[0].textContent, 'gpu')
  const deployments = sections[2].children[1]
  assert.equal(deployments.children.length, 2)
  assert.ok(deployments.children[0].children[0].children[1].className.includes('vos-tone-ok'))
  assert.ok(deployments.children[1].children[0].children[1].className.includes('vos-tone-danger'))
  assert.equal(deployments.children[1].children[1].textContent, 'BACKEND_FAILED')
  const { t: translate } = await import(pathToFileURL(path.resolve(__dirname, '../../vos/remote-compute/compute/i18n.js')).href)
  const { t: translateSelection } = await import(pathToFileURL(path.resolve(__dirname, '../../vos/remote-compute/i18n.js')).href)
  let configuredLocale = 'zh'
  let localeListener
  global.comfyAPI.app.app.extensionManager.setting = {
    get: (name) => name === 'Comfy.Locale' ? configuredLocale : undefined,
    onSettingChanged(listener) { localeListener = listener; return () => { localeListener = undefined } }
  }
  assert.equal(translate('title'), '远程计算', 'ComfyUI locale setting selects Simplified Chinese')
  assert.equal(translateSelection('menu'), '在计算节点执行')
  configuredLocale = 'zh-TW'
  assert.equal(translate('title'), '遠端計算', 'ComfyUI locale setting selects Traditional Chinese')
  assert.equal(translateSelection('menu'), '在計算節點執行')
  configuredLocale = 'en'
  assert.equal(translate('title'), 'Remote compute', 'ComfyUI locale setting selects English')
  const { onLocaleChange } = await import(pathToFileURL(path.resolve(__dirname, '../../vos/remote-compute/i18n.js')).href)
  let changedTo = null
  onLocaleChange((locale) => { changedTo = locale })
  configuredLocale = 'zh-TW'
  localeListener({ id: 'Comfy.Locale' })
  assert.equal(changedTo, 'zh-TW', 'locale change notifies rendered UI')
  assert.equal(registered.label, '遠端計算', 'sidebar tab label follows locale changes')
  console.log('compute sidebar test passed')
})().catch((error) => {
  console.error(error)
  process.exit(1)
})
