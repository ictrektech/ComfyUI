const assert = require('assert')
const path = require('path')

global.window = global
const elements = []
const document = {
  getElementById: () => null,
  createElement: () => ({
    style: {}, textContent: '', className: '', setAttribute() {},
    append() {}, addEventListener() {}, showModal() { this.open = true }, remove() {}
  }),
  head: { append() {} },
  body: { append(el) { elements.push(el) } }
}
global.document = document
Object.defineProperty(global, 'navigator', { value: { language: 'en-US' }, configurable: true })

const delay = (ms) => new Promise((resolve) => setTimeout(resolve, ms))
const preflightBodies = []
let missing = false
global.fetch = async (url, options) => {
  if (url.endsWith('compute/selection/placements')) {
    return { ok: true, json: async () => [{ deployment_id: 'a'.repeat(32), label: 'gpu :8188', node_name: 'gpu' }] }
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
const api = {}
const prompt = {
  '1': { class_type: 'LoadImage', inputs: { image: 'cat.png' } },
  '2': { class_type: 'VAEEncode', inputs: { pixels: ['1', 0], vae: ['3', 2] } },
  '3': { class_type: 'CheckpointLoaderSimple', inputs: { ckpt_name: 'm.safetensors' } },
  '4': { class_type: 'SaveImage', inputs: { images: ['2', 0], filename_prefix: 'x' } }
}
const graph = {
  getNodeById: (id) => ({
    '1': { inputs: [], outputs: [{ type: 'IMAGE' }] },
    '2': { inputs: [{ name: 'pixels', type: 'IMAGE' }, { name: 'vae', type: 'VAE' }], outputs: [{ type: 'LATENT' }] },
    '3': { inputs: [], outputs: [{ type: 'MODEL' }, { type: 'CLIP' }, { type: 'VAE' }] },
    '4': { inputs: [{ name: 'images', type: 'IMAGE' }], outputs: [] }
  })[String(id)]
}
const app = {
  graph,
  extensionManager: {},
  registerExtension(value) { extension = value },
  async graphToPrompt() { return { output: JSON.parse(JSON.stringify(prompt)), workflow: {} } },
  async queuePrompt(number, batch) {
    return api.queuePrompt(number, { output: JSON.parse(JSON.stringify(prompt)), workflow: {} }, {})
  }
}
window.comfyAPI = { app: { app }, api: { api } }
require(path.resolve(__dirname, '../../vos/remote-selection.js'))

async function main() {
  await delay(120)
  assert.ok(extension, 'extension registered')
  const canvas = { selectedItems: new Set([
    { id: 2, type: 'VAEEncode', inputs: [], outputs: [] },
    { id: 3, type: 'CheckpointLoaderSimple', inputs: [], outputs: [] }
  ]) }
  const items = extension.getCanvasMenuItems(canvas)
  assert.equal(items.length, 1)
  assert.equal(items[0].submenu.options.length, 1)
  setTimeout(() => {
    api.queuePrompt = async (number, data) => {
      lastRewritten = data.output
      return { prompt_id: 'p1' }
    }
  }, 150)
  await items[0].submenu.options[0].callback()
  assert.ok(lastRewritten, 'queued rewritten prompt after wrapper became ready')
  assert.equal(preflightBodies.at(-1).typed, true)
  const proxyId = Object.keys(lastRewritten).find((id) => lastRewritten[id].class_type === 'SchedulerSubgraphCompute')
  assert.ok(proxyId, 'proxy node inserted')
  assert.ok(!lastRewritten['2'] && !lastRewritten['3'], 'selected nodes removed from submitted prompt')
  assert.ok(lastRewritten['1'] && lastRewritten['4'], 'other nodes stay local')
  assert.deepEqual(lastRewritten['4'].inputs.images, [proxyId, 0], 'downstream rewired to proxy')
  const proxy = lastRewritten[proxyId].inputs
  assert.equal(proxy.placement, 'gpu :8188')
  assert.deepEqual(proxy.in_0, ['1', 0], 'boundary input wired')
  const inner = JSON.parse(proxy.graph)
  assert.deepEqual(Object.keys(inner).sort(), ['2', '3'])
  const bindings = JSON.parse(proxy.bindings)
  assert.equal(bindings.inputs.length, 1)
  assert.equal(bindings.inputs[0].key, 'in_0')
  assert.equal(bindings.inputs[0].node, '2')
  assert.equal(bindings.inputs[0].input, 'pixels')
  assert.equal(bindings.inputs[0].type, 'IMAGE')
  assert.equal(bindings.outputs.length, 1)
  assert.equal(bindings.outputs[0].node, '2')
  assert.equal(bindings.outputs[0].slot, 0)
  assert.equal(bindings.outputs[0].type, 'LATENT')
  assert.equal(prompt['2'].inputs.pixels[0], '1', 'original prompt untouched')

  lastRewritten = null
  missing = true
  await items[0].submenu.options[0].callback()
  assert.equal(lastRewritten, null, 'no prompt queued when preflight reports missing items')
  assert.ok(elements.some((el) => el.className === 'vos-remote-dialog'), 'missing dialog shown')
}

main().then(() => process.exit(0)).catch((error) => {
  console.error(error)
  process.exit(1)
})
