const assert = require('assert')
const path = require('path')

global.window = global
const bodyChildren = []
const headChildren = []
function makeElement(tag) {
  const element = {
    tagName: tag.toUpperCase(),
    style: {},
    className: '',
    textContent: '',
    value: '',
    disabled: false,
    hidden: false,
    title: '',
    type: '',
    children: [],
    events: {},
    classes: new Set(),
    get classList() {
      const self = this
      return {
        add(name) { self.classes.add(name) },
        remove(name) { self.classes.delete(name) },
        contains(name) { return self.classes.has(name) }
      }
    },
    setAttribute(name, value) { this[name] = value },
    append(...nodes) {
      for (const node of nodes) {
        if (node) {
          node.parent = this
          this.children.push(node)
        }
      }
    },
    appendChild(node) { this.append(node); return node },
    replaceChildren(...nodes) { this.children = []; this.append(...nodes) },
    remove() {
      if (this.parent) this.parent.children = this.parent.children.filter((child) => child !== this)
    },
    addEventListener(type, listener) { this.events[type] = listener },
    click() { this.events.click?.({ preventDefault() {}, stopPropagation() {} }) },
    showModal() { this.open = true },
    close() { this.open = false; this.events.close?.() },
    get firstChild() { return this.children[0] || null }
  }
  return element
}
const document = {
  getElementById: () => null,
  createElement: makeElement,
  head: { append(element) { headChildren.push(element) } },
  body: { append(...elements) { bodyChildren.push(...elements) } }
}
global.document = document
Object.defineProperty(global, 'navigator', { value: { language: 'en-US' }, configurable: true })
global.requestAnimationFrame = (callback) => setTimeout(callback, 0)
const delay = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

const preflightBodies = []
let missing = false
global.fetch = async (url, options) => {
  if (url.endsWith('compute/selection/placements')) {
    return { ok: true, json: async () => [
      { deployment_id: 'a'.repeat(32), label: 'gpu :8188', node_name: 'gpu' },
      { deployment_id: 'b'.repeat(32), label: 'gpu2 :8189', node_name: 'gpu2' }
    ] }
  }
  if (url.endsWith('compute/preflight')) {
    preflightBodies.push(JSON.parse(options.body))
    return { ok: true, json: async () => missing
      ? { ok: false, missing_nodes: [{ class_type: 'Missing', node: '4', title: 'Missing' }] }
      : { ok: true } }
  }
  throw new Error('unexpected fetch ' + url)
}

let extension = null
let lastRewritten = null
const api = {
  events: {},
  addEventListener(type, listener) { this.events[type] = listener }
}
const node = (id, type, inputs, outputs, bounds = [0, 0, 120, 60]) => ({
  id, type, title: type, inputs, outputs, pos: [bounds[0], bounds[1]], size: [bounds[2], bounds[3]],
  getBounding: () => bounds, constructor: { nodeData: {} }
})
const nodes = {
  '1': node(1, 'LoadImage', [], [{ type: 'IMAGE' }], [0, 0, 100, 50]),
  '2': node(2, 'VAEEncode', [{ name: 'pixels', type: 'IMAGE', link: 1 }, { name: 'vae', type: 'VAE', link: 2 }], [{ type: 'LATENT' }], [200, 0, 120, 60]),
  '3': node(3, 'CheckpointLoaderSimple', [], [{ type: 'MODEL' }, { type: 'CLIP' }, { type: 'VAE' }], [200, 100, 120, 60]),
  '4': node(4, 'SaveImage', [{ name: 'images', type: 'IMAGE', link: 3 }], [], [400, 0, 120, 60]),
  '5': node(5, 'LoadImage', [], [{ type: 'IMAGE' }], [0, 300, 100, 50]),
  '6': node(6, 'VAEEncode', [{ name: 'pixels', type: 'IMAGE', link: 4 }, { name: 'vae', type: 'VAE', link: 5 }], [{ type: 'LATENT' }], [200, 300, 120, 60]),
  '7': node(7, 'CheckpointLoaderSimple', [], [{ type: 'MODEL' }, { type: 'CLIP' }, { type: 'VAE' }], [200, 400, 120, 60]),
  '8': node(8, 'SaveImage', [{ name: 'images', type: 'IMAGE', link: 6 }], [], [400, 300, 120, 60])
}
const prompt = {
  '1': { class_type: 'LoadImage', inputs: { image: 'cat.png' } },
  '2': { class_type: 'VAEEncode', inputs: { pixels: ['1', 0], vae: ['3', 2] } },
  '3': { class_type: 'CheckpointLoaderSimple', inputs: { ckpt_name: 'm.safetensors' } },
  '4': { class_type: 'SaveImage', inputs: { images: ['2', 0], filename_prefix: 'x' } },
  '5': { class_type: 'LoadImage', inputs: { image: 'dog.png' } },
  '6': { class_type: 'VAEEncode', inputs: { pixels: ['5', 0], vae: ['7', 2] } },
  '7': { class_type: 'CheckpointLoaderSimple', inputs: { ckpt_name: 'm2.safetensors' } },
  '8': { class_type: 'SaveImage', inputs: { images: ['6', 0], filename_prefix: 'y' } }
}
const graph = {
  extra: {},
  _nodes: Object.values(nodes),
  links: {
    1: { origin_id: 1, origin_slot: 0, target_id: 2, target_slot: 0 },
    2: { origin_id: 3, origin_slot: 2, target_id: 2, target_slot: 1 },
    3: { origin_id: 2, origin_slot: 0, target_id: 4, target_slot: 0 },
    4: { origin_id: 5, origin_slot: 0, target_id: 6, target_slot: 0 },
    5: { origin_id: 7, origin_slot: 2, target_id: 6, target_slot: 1 },
    6: { origin_id: 6, origin_slot: 0, target_id: 8, target_slot: 0 }
  },
  getNodeById: (id) => nodes[String(id)],
  change() {}
}
const canvas = {
  selectedItems: new Set(),
  canvas: { getBoundingClientRect: () => ({ left: 0, top: 0, width: 1000, height: 800 }) },
  ds: { scale: 1, offset: [0, 0] },
  onSelectionChange: null,
  onRender: null,
  selectItems(items) { this.selectedItems = new Set(items); this.onSelectionChange?.({}) },
  setDirty() {}
}
const app = {
  graph,
  canvas,
  extensionManager: {},
  registerExtension(value) { extension = value },
  async graphToPrompt() { return { output: JSON.parse(JSON.stringify(prompt)), workflow: {} } },
  async queuePrompt(number, batch) {
    return api.queuePrompt(number, { output: JSON.parse(JSON.stringify(prompt)), workflow: {} }, {})
  }
}
window.comfyAPI = { app: { app }, api: { api } }
require(path.resolve(__dirname, '../../vos/remote-selection.js'))

function select(...ids) {
  canvas.selectedItems = new Set(ids.map((id) => nodes[String(id)]))
  canvas.onSelectionChange?.({})
}
function menuOption(placementIndex = 0) {
  const items = extension.getCanvasMenuItems(canvas)
  assert.equal(items.length, 1)
  return items[0].submenu.options[placementIndex]
}

async function main() {
  await delay(120)
  assert.ok(extension, 'extension registered')
  const recommendBar = bodyChildren.find((element) => element.className === 'vos-remote-recommend-bar')
  const recommendPanel = bodyChildren.find((element) => element.className === 'vos-remote-recommend-panel')
  const layer = bodyChildren.find((element) => element.className === 'vos-remote-layer')
  assert.ok(recommendBar.classList.contains('visible'), 'recommend bar visible')
  assert.ok(recommendPanel.classList.contains('visible'), 'recommend panel visible')
  assert.equal(recommendPanel.children.length, 2, 'two recommended regions')
  assert.equal(layer.children.filter((element) => element.className === 'vos-remote-recommend').length, 2)

  recommendPanel.children[0].click()
  await delay(30)
  assert.deepEqual([...canvas.selectedItems].map((item) => String(item.id)).sort(), ['2', '3'])
  let toolbar = bodyChildren.find((element) => element.className === 'vos-remote-toolbar')
  assert.ok(toolbar.classList.contains('visible'))
  assert.equal(toolbar.vosSelect.disabled, false)
  assert.ok(toolbar.vosHint.textContent.includes('Ready for remote'))
  assert.equal(toolbar.vosComplete.hidden, true)

  select(2)
  await delay(30)
  assert.equal(toolbar.vosSelect.disabled, true)
  assert.ok(toolbar.vosHint.textContent.includes('VAE'))
  assert.equal(toolbar.vosComplete.hidden, false)
  toolbar.vosComplete.click()
  await delay(30)
  assert.deepEqual([...canvas.selectedItems].map((item) => String(item.id)).sort(), ['2', '3'])
  assert.equal(toolbar.vosSelect.disabled, false)
  assert.equal(toolbar.vosComplete.hidden, true)

  select(2, 3)
  setTimeout(() => {
    api.queuePrompt = async (number, data) => {
      lastRewritten = data.output
      return { prompt_id: 'p1' }
    }
  }, 150)
  await menuOption(0).callback()
  assert.ok(lastRewritten, 'queued rewritten prompt after wrapper became ready')
  assert.equal(preflightBodies.length, 1)
  assert.equal(preflightBodies[0].typed, true)
  const firstProxy = Object.keys(lastRewritten).find((id) => lastRewritten[id].class_type === 'SchedulerSubgraphCompute')
  assert.ok(firstProxy, 'first proxy node inserted')
  assert.ok(!lastRewritten['2'] && !lastRewritten['3'], 'first region nodes removed')
  assert.ok(lastRewritten['1'] && lastRewritten['4'], 'local nodes stay')
  assert.deepEqual(lastRewritten['4'].inputs.images, [firstProxy, 0], 'first downstream rewired')
  assert.equal(lastRewritten[firstProxy].inputs.placement, 'gpu :8188')
  assert.equal(JSON.parse(lastRewritten[firstProxy].inputs.bindings).outputs[0].type, 'LATENT')
  assert.equal(graph.extra.vosRemoteRegions.length, 1)
  assert.deepEqual(graph.extra.vosRemoteRegions[0].nodes, ['2', '3'])

  await delay(30)
  assert.equal(recommendPanel.children.length, 1, 'bound region is no longer recommended')
  assert.equal(layer.children.filter((element) => element.className === 'vos-remote-recommend').length, 1)
  const recommendToggle = recommendBar.children[0]
  recommendToggle.click()
  assert.equal(recommendPanel.classList.contains('visible'), false)
  assert.equal(recommendPanel.children.length, 0)
  assert.equal(layer.children.filter((element) => element.className === 'vos-remote-recommend').length, 0)
  recommendToggle.click()
  assert.equal(recommendPanel.classList.contains('visible'), true)
  assert.equal(recommendPanel.children.length, 1)
  assert.equal(layer.children.filter((element) => element.className === 'vos-remote-recommend').length, 1)
  assert.ok(toolbar && toolbar.classList.contains('visible'))
  assert.equal(toolbar.vosSelect.value, 'a'.repeat(32))
  toolbar.vosSelect.value = 'b'.repeat(32)
  toolbar.vosSelect.events.change()
  assert.equal(graph.extra.vosRemoteRegions[0].deployment_id, 'b'.repeat(32))
  assert.equal(graph.extra.vosRemoteRegions[0].label, 'gpu2 :8189')
  toolbar.vosSelect.value = 'a'.repeat(32)
  toolbar.vosSelect.events.change()
  assert.equal(graph.extra.vosRemoteRegions[0].deployment_id, 'a'.repeat(32))
  assert.equal(graph.extra.vosRemoteRegions[0].label, 'gpu :8188')

  select(6, 7)
  await menuOption(1).callback()
  assert.equal(preflightBodies.length, 3, 'both regions preflighted')
  const proxies = Object.keys(lastRewritten).filter((id) => lastRewritten[id].class_type === 'SchedulerSubgraphCompute')
  assert.equal(proxies.length, 2, 'two proxies in one prompt')
  assert.deepEqual(proxies.map((id) => lastRewritten[id].inputs.placement).sort(), ['gpu :8188', 'gpu2 :8189'])
  const proxyA = proxies.find((id) => lastRewritten[id].inputs.placement === 'gpu :8188')
  const proxyB = proxies.find((id) => lastRewritten[id].inputs.placement === 'gpu2 :8189')
  assert.deepEqual(lastRewritten['4'].inputs.images, [proxyA, 0])
  assert.deepEqual(lastRewritten['8'].inputs.images, [proxyB, 0])
  assert.equal(graph.extra.vosRemoteRegions.length, 2)
  assert.equal(preflightBodies.at(-1).typed, true)
  await delay(30)
  assert.equal(recommendBar.classList.contains('visible'), false, 'recommend bar hides with no candidates')
  assert.equal(recommendPanel.children.length, 0)
  assert.equal(layer.children.filter((element) => element.className === 'vos-remote-recommend').length, 0)

  lastRewritten = null
  missing = true
  select(6, 7)
  await menuOption(1).callback()
  assert.equal(lastRewritten, null, 'no prompt queued when preflight fails')
  assert.ok(bodyChildren.some((el) => el.className === 'vos-remote-dialog'), 'missing dialog shown')
}

main().then(() => process.exit(0)).catch((error) => {
  console.error(error)
  process.exit(1)
})
