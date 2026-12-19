import { isOutputNode } from './selection/model.js'

export const app = () => window.comfyAPI?.app?.app

export function graph() {
  return app()?.graph
}

export function graphNode(nodeId) {
  const current = app()?.graph
  return current?.getNodeById?.(Number.isNaN(Number(nodeId)) ? nodeId : Number(nodeId))
    || current?.getNodeById?.(nodeId)
}

export function outputType(nodeId, slot) {
  return graphNode(nodeId)?.outputs?.[slot]?.type || null
}

export function nodeInputType(nodeId, name) {
  const node = graphNode(nodeId)
  const input = node?.inputs?.find((entry) => entry.name === name || entry.widget?.name === name)
  return input?.type || null
}

export function allGraphNodes(currentGraph = graph()) {
  if (!currentGraph) return []
  if (Array.isArray(currentGraph._nodes)) return currentGraph._nodes
  if (Array.isArray(currentGraph.nodes)) return currentGraph.nodes
  if (typeof currentGraph.getNodes === 'function') return currentGraph.getNodes()
  return []
}

export function getGraphLink(currentGraph, id) {
  const links = currentGraph?.links
  if (!links) return null
  if (typeof links.get === 'function') return links.get(id) || links.get(Number(id)) || null
  if (Array.isArray(links)) return links.find((link) => link && (link.id === id || String(link.id) === String(id))) || null
  return links[id] || links[String(id)] || null
}

export function graphData(currentGraph = graph()) {
  const nodes = allGraphNodes(currentGraph)
  const nodesById = new Map(nodes.map((node) => [String(node.id), node]))
  const edges = []
  for (const target of nodes) {
    const inputs = target.inputs || []
    for (let slot = 0; slot < inputs.length; slot++) {
      const input = inputs[slot]
      if (!input || input.link == null) continue
      const link = getGraphLink(currentGraph, input.link)
      if (!link) continue
      const sourceId = String(link.origin_id ?? link.originId)
      const sourceSlot = link.origin_slot ?? link.originSlot ?? 0
      const source = nodesById.get(sourceId)
      if (!source) continue
      edges.push({
        source: sourceId,
        sourceSlot,
        target: String(target.id),
        targetSlot: slot,
        input: input.name || input.widget?.name || ('in_' + slot),
        sourceType: source.outputs?.[sourceSlot]?.type || null,
        targetType: input.type || null
      })
    }
  }
  return { nodes, nodesById, edges }
}

export function selectedNodes(canvas) {
  const items = canvas?.selectedItems ? [...canvas.selectedItems] : []
  return items.filter((item) => item && item.id != null && typeof item.type === 'string'
    && Array.isArray(item.inputs) && Array.isArray(item.outputs))
    .map((item) => ({
      id: String(item.id),
      title: item.title || item.type,
      output: !!isOutputNode(item)
    }))
}

export function executableNodes(nodes) {
  return nodes.filter((node) => !node.output)
}

export function nodesBounds(nodes) {
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity
  for (const node of nodes) {
    const bounds = node.getBounding?.() || [node.pos?.[0] ?? node.x ?? 0, node.pos?.[1] ?? node.y ?? 0,
      node.size?.[0] ?? node.width ?? 0, node.size?.[1] ?? node.height ?? 0]
    minX = Math.min(minX, bounds[0])
    minY = Math.min(minY, bounds[1])
    maxX = Math.max(maxX, bounds[0] + bounds[2])
    maxY = Math.max(maxY, bounds[1] + bounds[3])
  }
  if (!Number.isFinite(minX) || !Number.isFinite(minY) || maxX <= minX || maxY <= minY) return null
  return { minX, minY, maxX, maxY }
}

export function centerNodes(nodes) {
  const canvas = app()?.canvas
  if (!canvas?.ds || !canvas?.canvas?.getBoundingClientRect || !nodes?.length) return
  const bounds = nodesBounds(nodes)
  const rect = canvas.canvas.getBoundingClientRect()
  if (!bounds || !rect?.width || !rect?.height || !Array.isArray(canvas.ds.offset)) return
  const scale = canvas.ds.scale || 1
  canvas.ds.offset[0] = rect.width / (2 * scale) - (bounds.minX + bounds.maxX) / 2
  canvas.ds.offset[1] = rect.height / (2 * scale) - (bounds.minY + bounds.maxY) / 2
  canvas.setDirty?.(true, true)
}
