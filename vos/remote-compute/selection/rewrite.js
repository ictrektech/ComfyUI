import { MAX_INPUTS, MAX_OUTPUTS } from '../constants.js'
import { t } from '../i18n.js'
import { state } from '../state.js'
import { graphNode, nodeInputType, outputType } from '../canvas.js'
import { checkType, isLink, isOutputNode, needsTypedTransport } from './model.js'
import { loadRegions } from './regions.js'

export function rewriteRegions(prompt) {
  if (!prompt || typeof prompt !== 'object') throw new Error(t('emptySelection'))
  loadRegions(true)
  const states = []
  const ownerByNode = new Map()
  let proxyId = 1
  for (const key of Object.keys(prompt)) {
    const number = Number(key)
    if (Number.isInteger(number) && number >= proxyId) proxyId = number + 1
  }
  for (const region of state.regions) {
    const placement = state.placements.find((entry) => entry.deployment_id === region.deployment_id)
    if (!placement) throw new Error(t('unknownDeployment') + (region.label || region.deployment_id))
    const selected = new Set()
    for (const id of region.nodes) {
      if (!Object.prototype.hasOwnProperty.call(prompt, id)) continue
      if (isOutputNode(graphNode(id))) continue
      if (ownerByNode.has(id)) throw new Error(t('overlappingRegion'))
      ownerByNode.set(id, region.id)
      selected.add(id)
    }
    if (!selected.size) throw new Error(t('emptySelection'))
    const neighbors = new Map([...selected].map((id) => [id, new Set()]))
    for (const id of selected) {
      for (const value of Object.values(prompt[id].inputs || {})) {
        if (!isLink(value, prompt)) continue
        const source = value[0]
        if (!selected.has(source)) continue
        neighbors.get(id).add(source)
        neighbors.get(source).add(id)
      }
    }
    let components = 0
    const seen = new Set()
    for (const start of selected) {
      if (seen.has(start)) continue
      components++
      const stack = [start]
      seen.add(start)
      while (stack.length) {
        const current = stack.pop()
        for (const next of neighbors.get(current)) {
          if (!seen.has(next)) {
            seen.add(next)
            stack.push(next)
          }
        }
      }
    }
    if (components > 1) throw new Error(`${region.label || t('toolbarRegion')}: ${t('disconnected')}`)
    states.push({
      region, placement, selected,
      inner: Object.fromEntries([...selected].map((id) => [id, JSON.parse(JSON.stringify(prompt[id]))])),
      inputBindings: [], outputBindings: [], outputMap: new Map(), proxyInputs: {},
      proxyId: String(proxyId++)
    })
  }
  const stateByNode = new Map()
  for (const region of states) for (const id of region.selected) stateByNode.set(id, region)
  const addOutput = (region, sourceId, slot) => {
    const key = sourceId + ':' + slot
    if (region.outputMap.has(key)) return region.outputMap.get(key)
    if (region.outputBindings.length >= MAX_OUTPUTS) throw new Error(t('tooManyOutputs'))
    const type = outputType(sourceId, slot)
    checkType(type)
    const index = region.outputBindings.length
    region.outputMap.set(key, index)
    region.outputBindings.push({ node: sourceId, slot, type })
    return index
  }
  for (const region of states) {
    for (const id of region.selected) {
      const inputs = region.inner[id].inputs || {}
      for (const [name, value] of Object.entries(inputs)) {
        if (!isLink(value, prompt)) continue
        const source = String(value[0])
        if (region.selected.has(source)) continue
        checkType(outputType(source, value[1]))
        checkType(nodeInputType(id, name))
        if (region.inputBindings.length >= MAX_INPUTS) throw new Error(t('tooManyInputs'))
        const key = 'in_' + region.inputBindings.length
        region.inputBindings.push({ key, node: id, input: name, type: nodeInputType(id, name) })
        const sourceRegion = stateByNode.get(source)
        if (sourceRegion) {
          const index = addOutput(sourceRegion, source, value[1])
          region.proxyInputs[key] = [sourceRegion.proxyId, index]
        } else {
          region.proxyInputs[key] = [value[0], value[1]]
        }
      }
    }
  }
  const copy = JSON.parse(JSON.stringify(prompt))
  for (const [id, node] of Object.entries(copy)) {
    if (stateByNode.has(id)) continue
    const inputs = node.inputs || {}
    for (const [name, value] of Object.entries(inputs)) {
      if (!isLink(value, prompt)) continue
      const source = String(value[0])
      const sourceRegion = stateByNode.get(source)
      if (!sourceRegion) continue
      checkType(outputType(source, value[1]))
      checkType(nodeInputType(id, name))
      const index = addOutput(sourceRegion, source, value[1])
      node.inputs[name] = [sourceRegion.proxyId, index]
    }
  }
  for (const region of states) {
    if (!region.outputBindings.length) throw new Error(`${region.region.label || t('toolbarRegion')}: ${t('noRegionOutput')}`)
    for (const id of region.selected) delete copy[id]
    copy[region.proxyId] = {
      class_type: 'SchedulerSubgraphCompute',
      _meta: { title: t('remoteNodeTitle', { label: region.placement.label }) },
      inputs: {
        placement: region.placement.label,
        graph: JSON.stringify(region.inner),
        bindings: JSON.stringify({ inputs: region.inputBindings, outputs: region.outputBindings }),
        ...region.proxyInputs
      }
    }
  }
  return {
    prompt: copy,
    jobs: states.map((region) => ({
      region: region.region,
      placement: region.placement,
      inner: region.inner,
      typed: needsTypedTransport(region.outputBindings, region.inputBindings)
    }))
  }
}
