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
    contains(node) {
      for (let current = node; current; current = current.parent) {
        if (current === this) return true
      }
      return false
    },
    click() { this.events.click?.({ preventDefault() {}, stopPropagation() {} }) },
    showModal() { this.open = true },
    close() { this.open = false; this.events.close?.() },
    get firstChild() { return this.children[0] || null }
  }
  return element
}
const document = {
  events: {},
  getElementById: () => null,
  createElement: makeElement,
  addEventListener(type, listener) { this.events[type] = listener },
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
let groupSeq = 0
class MockGroup {
  constructor() {
    this.id = ++groupSeq
    this.title = 'Group'
    this.color = '#335'
    this.flags = {}
    this.graph = null
    this.resized = []
  }
  resizeTo(items, padding = 10) {
    const nodes = [...items].filter((item) => item && typeof item.getBounding === 'function')
    this.resized = nodes.map((item) => String(item.id))
    if (!nodes.length) return
    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity
    for (const item of nodes) {
      const [x, y, w, h] = item.getBounding()
      minX = Math.min(minX, x)
      minY = Math.min(minY, y)
      maxX = Math.max(maxX, x + w)
      maxY = Math.max(maxY, y + h)
    }
    this._bounds = [minX - padding, minY - padding, maxX - minX + padding * 2, maxY - minY + padding * 2]
  }
  recomputeInsideNodes() {}
  getBounding() { return this._bounds || [0, 0, 0, 0] }
}
window.LGraphGroup = MockGroup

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
  _groups: [],
  add(group) {
    group.graph = this
    this._groups.push(group)
  },
  remove(group) {
    this._groups = this._groups.filter((entry) => entry !== group)
    group.graph = null
  },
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
  graph,
  selectedItems: new Set(),
  canvas: { getBoundingClientRect: () => ({ left: 0, top: 0, width: 1000, height: 800 }) },
  ds: { scale: 1, offset: [0, 0] },
  onSelectionChange: null,
  onRender: null,
  onDrawBackground: null,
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
  const item = items.find((entry) => entry.content === 'Run on compute node')
  assert.ok(item, 'remote compute menu exists')
  return item.submenu.options[placementIndex]
}
function byClass(name) {
  return bodyChildren.find((element) => String(element.className).split(/\s+/).includes(name))
}
function command(id) {
  const entry = extension.commands.find((item) => item.id === id)
  assert.ok(entry, 'command exists: ' + id)
  return entry
}
function openCommand(id) {
  return command(id).function()
}
const drawOps = []
const ctx = {
  save() {}, restore() {}, beginPath() {}, closePath() {},
  roundRect(x, y, width, height, radius) { drawOps.push(['roundRect', x, y, width, height, radius]) },
  rect(...args) { drawOps.push(['rect', ...args]) },
  fill() { drawOps.push(['fill']) },
  stroke() { drawOps.push(['stroke']) },
  setLineDash() {},
  measureText(text) { return { width: text.length * 6 } },
  fillText(text) { drawOps.push(['fillText', text]) }
}
function drawNow() {
  drawOps.length = 0
  canvas.onDrawBackground?.(ctx, [0, 0, 1000, 800])
  return drawOps
}

async function main() {
  await delay(120)
  assert.ok(extension, 'extension registered')
  assert.equal(extension.commands.length, 2)
  assert.deepEqual(extension.getSelectionToolboxCommands(), [], 'no selection toolbox commands without selection')
  assert.equal(byClass('vos-remote-layer'), undefined, 'no DOM overlay layer')
  assert.equal(byClass('vos-remote-recommend-bar'), undefined, 'no fixed recommendation bar')
  let ops = drawNow()
  assert.equal(ops.filter((op) => op[0] === 'roundRect').length, 0, 'markers hidden by default')

  select(2)
  await delay(30)
  assert.deepEqual(extension.getSelectionToolboxCommands(), [
    'Vos.RemoteSelection.Open',
    'Vos.RemoteSelection.Recommend'
  ])
  openCommand('Vos.RemoteSelection.Recommend')
  await delay(20)
  const recommendPanel = byClass('vos-remote-recommend-panel')
  assert.ok(recommendPanel && recommendPanel.classList.contains('visible'), 'recommend popover visible')
  let header = recommendPanel.children.find((element) => element.className === 'vos-remote-recommend-header')
  let toggleButton = header.children[1]
  assert.equal(toggleButton.children[1].textContent, 'Show markers')
  assert.ok(toggleButton.children[0].className.includes('lucide--eye'))
  toggleButton.click()
  await delay(20)
  ops = drawNow()
  assert.equal(ops.filter((op) => op[0] === 'roundRect').length, 4, 'two canvas frames with labels')
  assert.equal(ops.filter((op) => op[0] === 'fillText' && op[1].includes('Recommended regions')).length, 2)
  header = recommendPanel.children.find((element) => element.className === 'vos-remote-recommend-header')
  toggleButton = header.children[1]
  assert.equal(toggleButton.children[1].textContent, 'Hide markers')
  assert.ok(toggleButton.children[0].className.includes('lucide--eye-off'))
  let cards = recommendPanel.children.filter((element) => element.className === 'vos-remote-recommend-card')
  assert.equal(cards.length, 2, 'two recommended regions')
  cards[0].click()
  await delay(30)
  assert.deepEqual([...canvas.selectedItems].map((item) => String(item.id)).sort(), ['2', '3'])
  assert.equal(recommendPanel.classList.contains('visible'), false, 'recommend popover closes after selection')

  openCommand('Vos.RemoteSelection.Open')
  await delay(20)
  let toolbar = byClass('vos-remote-toolbar')
  assert.ok(toolbar.classList.contains('visible'), 'remote popover visible')
  assert.equal(toolbar.vosSelect.disabled, false)
  assert.ok(toolbar.vosHint.textContent.includes('Ready for remote'))
  assert.equal(toolbar.vosComplete.hidden, true)

  select(2)
  await delay(30)
  assert.equal(toolbar.classList.contains('visible'), false, 'selection change closes popover')
  openCommand('Vos.RemoteSelection.Open')
  await delay(20)
  assert.equal(toolbar.vosSelect.disabled, true)
  assert.ok(toolbar.vosHint.textContent.includes('VAE'))
  assert.equal(toolbar.vosComplete.hidden, false)
  toolbar.vosComplete.click()
  await delay(30)
  assert.deepEqual([...canvas.selectedItems].map((item) => String(item.id)).sort(), ['2', '3'])
  assert.equal(toolbar.classList.contains('visible'), true, 'completion keeps popover open')
  assert.equal(toolbar.vosSelect.disabled, false)
  assert.equal(toolbar.vosComplete.hidden, true)

  document.events.pointerdown({ target: toolbar.vosSelect })
  assert.equal(toolbar.classList.contains('visible'), true, 'pointerdown inside popover keeps it open')
  document.events.pointerdown({ target: nodes['1'] })
  assert.equal(toolbar.classList.contains('visible'), false, 'pointerdown outside closes popover')
  openCommand('Vos.RemoteSelection.Open')
  await delay(20)
  assert.equal(toolbar.classList.contains('visible'), true)
  document.events.keydown({ key: 'Escape' })
  assert.equal(toolbar.classList.contains('visible'), false, 'Escape closes popover')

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
  assert.equal(graph._groups.length, 1, 'native group created for region')
  const groupA = graph._groups[0]
  assert.equal(groupA.flags.vosRemoteRegionId, graph.extra.vosRemoteRegions[0].id)
  assert.ok(groupA.title.includes('gpu :8188'))
  assert.deepEqual(groupA.resized.slice().sort(), ['2', '3'])
  assert.equal(bodyChildren.some((element) => element.className === 'vos-remote-region'), false)
  ops = drawNow()
  assert.equal(ops.filter((op) => op[0] === 'roundRect').length, 2, 'one remaining canvas recommendation frame')

  openCommand('Vos.RemoteSelection.Recommend')
  await delay(20)
  cards = recommendPanel.children.filter((element) => element.className === 'vos-remote-recommend-card')
  assert.equal(cards.length, 1, 'bound region is no longer recommended')
  header = recommendPanel.children.find((element) => element.className === 'vos-remote-recommend-header')
  assert.ok(header)
  toggleButton = header.children[1]
  assert.equal(toggleButton.className, 'vos-remote-recommend-toggle-button')
  assert.equal(toggleButton.children[1].textContent, 'Hide markers')
  assert.ok(toggleButton.children[0].className.includes('lucide--eye-off'))
  toggleButton.click()
  await delay(20)
  ops = drawNow()
  assert.equal(ops.filter((op) => op[0] === 'roundRect').length, 0, 'hidden markers are not drawn')
  const showButton = recommendPanel.children.find((element) => element.className === 'vos-remote-recommend-header').children[1]
  assert.equal(showButton.children[1].textContent, 'Show markers')
  assert.ok(showButton.children[0].className.includes('lucide--eye'))
  showButton.click()
  await delay(20)
  ops = drawNow()
  assert.equal(ops.filter((op) => op[0] === 'roundRect').length, 2)
  openCommand('Vos.RemoteSelection.Recommend')
  await delay(20)
  assert.equal(recommendPanel.classList.contains('visible'), false)

  openCommand('Vos.RemoteSelection.Open')
  await delay(20)
  assert.ok(toolbar.classList.contains('visible'))
  assert.equal(toolbar.vosSelect.value, 'a'.repeat(32))
  toolbar.vosSelect.value = 'b'.repeat(32)
  toolbar.vosSelect.events.change()
  assert.equal(graph.extra.vosRemoteRegions[0].deployment_id, 'b'.repeat(32))
  assert.equal(graph.extra.vosRemoteRegions[0].label, 'gpu2 :8189')
  assert.ok(groupA.title.includes('gpu2 :8189'))
  toolbar.vosSelect.value = 'a'.repeat(32)
  toolbar.vosSelect.events.change()
  assert.equal(graph.extra.vosRemoteRegions[0].deployment_id, 'a'.repeat(32))
  assert.equal(graph.extra.vosRemoteRegions[0].label, 'gpu :8188')
  assert.ok(groupA.title.includes('gpu :8188'))

  canvas.selectedItems = new Set([groupA])
  canvas.onSelectionChange?.({})
  await delay(30)
  assert.deepEqual(extension.getSelectionToolboxCommands(), [
    'Vos.RemoteSelection.Open',
    'Vos.RemoteSelection.Recommend'
  ])
  openCommand('Vos.RemoteSelection.Open')
  await delay(20)
  assert.ok(toolbar.classList.contains('visible'), 'selecting native group shows remote popover action')
  assert.equal(toolbar.vosSelect.value, 'a'.repeat(32))
  toolbar.vosSelect.value = 'b'.repeat(32)
  toolbar.vosSelect.events.change()
  assert.equal(graph.extra.vosRemoteRegions[0].deployment_id, 'b'.repeat(32))
  assert.ok(groupA.title.includes('gpu2 :8189'))
  toolbar.vosSelect.value = 'a'.repeat(32)
  toolbar.vosSelect.events.change()
  assert.ok(groupA.title.includes('gpu :8188'))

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
  assert.equal(graph._groups.length, 2, 'second native group created')
  await delay(30)
  assert.deepEqual(extension.getSelectionToolboxCommands(), [
    'Vos.RemoteSelection.Open',
    'Vos.RemoteSelection.Recommend'
  ])
  ops = drawNow()
  assert.equal(ops.filter((op) => op[0] === 'roundRect').length, 0)
  openCommand('Vos.RemoteSelection.Recommend')
  await delay(20)
  assert.equal(recommendPanel.classList.contains('visible'), true)
  assert.equal(recommendPanel.children.filter((element) => element.className === 'vos-remote-recommend-card').length, 0)
  assert.ok(recommendPanel.children.some((element) => element.className === 'vos-remote-recommend-empty'))
  openCommand('Vos.RemoteSelection.Recommend')
  await delay(20)
  assert.equal(recommendPanel.classList.contains('visible'), false)

  lastRewritten = null
  missing = true
  select(6, 7)
  await menuOption(1).callback()
  assert.equal(lastRewritten, null, 'no prompt queued when preflight fails')
  assert.ok(bodyChildren.some((el) => el.className === 'vos-remote-dialog'), 'missing dialog shown')

  const groupB = graph._groups.find((group) => group !== groupA)
  graph.remove(groupB)
  canvas.onRender?.({})
  await delay(30)
  assert.equal(graph.extra.vosRemoteRegions.length, 1, 'deleting native group removes region binding')
  assert.equal(graph._groups.length, 1)
  assert.equal(graph._groups[0], groupA)
}

main().then(() => process.exit(0)).catch((error) => {
  console.error(error)
  process.exit(1)
})
