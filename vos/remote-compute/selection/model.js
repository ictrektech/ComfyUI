import { FORBIDDEN_TYPES, HEAVY_NODE, MAX_INPUTS, MAX_OUTPUTS, SCALAR_TYPES } from '../constants.js'
import { isChinese, t } from '../i18n.js'

export function isOutputNode(node) {
  return !!node?.constructor?.nodeData?.output_node
}

export function isLink(value, prompt) {
  return Array.isArray(value) && value.length === 2
    && typeof value[0] === 'string'
    && Number.isInteger(value[1])
    && Object.prototype.hasOwnProperty.call(prompt, value[0])
}

export function forbiddenType(type) {
  if (!type || type === '*') return null
  const parts = String(type).split(',').map((part) => part.trim()).filter(Boolean)
  return parts.find((part) => FORBIDDEN_TYPES.has(part)) || null
}

export function checkType(type) {
  const bad = forbiddenType(type)
  if (bad) throw new Error(t('unsupportedType') + bad)
}

export function analyzeGroup(ids, data) {
  const selected = new Set()
  for (const value of ids || []) {
    const id = String(value)
    const node = data.nodesById.get(id)
    if (node && !isOutputNode(node)) selected.add(id)
  }
  if (!selected.size) return { valid: false, error: t('emptySelection'), inputs: 0, outputs: 0 }
  const neighbors = new Map([...selected].map((id) => [id, new Set()]))
  const inputMap = new Map()
  const outputMap = new Map()
  for (const edge of data.edges) {
    const sourceIn = selected.has(edge.source)
    const targetIn = selected.has(edge.target)
    if (sourceIn === targetIn) {
      if (sourceIn) {
        neighbors.get(edge.source).add(edge.target)
        neighbors.get(edge.target).add(edge.source)
      }
      continue
    }
    const bad = forbiddenType(edge.sourceType) || forbiddenType(edge.targetType)
    if (bad) return { valid: false, error: t('unsupportedType') + bad, inputs: 0, outputs: 0 }
    if (sourceIn) {
      const key = edge.source + ':' + edge.sourceSlot
      if (!outputMap.has(key)) outputMap.set(key, edge)
    } else {
      inputMap.set(edge.target + ':' + edge.input, edge)
    }
  }
  let components = 0
  const seen = new Set()
  for (const start of selected) {
    if (seen.has(start)) continue
    components++
    if (components > 1) return { valid: false, error: t('disconnected'), inputs: 0, outputs: 0 }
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
  if (inputMap.size > MAX_INPUTS) return { valid: false, error: t('tooManyInputs'), inputs: inputMap.size, outputs: outputMap.size }
  if (outputMap.size > MAX_OUTPUTS) return { valid: false, error: t('tooManyOutputs'), inputs: inputMap.size, outputs: outputMap.size }
  if (!outputMap.size) return { valid: false, error: t('noRegionOutput'), inputs: inputMap.size, outputs: 0 }
  return { valid: true, error: '', inputs: inputMap.size, outputs: outputMap.size }
}

export function closeGroup(initial, data) {
  const result = new Set(initial)
  let changed = true
  while (changed) {
    changed = false
    for (const edge of data.edges) {
      const sourceIn = result.has(edge.source)
      const targetIn = result.has(edge.target)
      if (sourceIn === targetIn) continue
      if (!forbiddenType(edge.sourceType) && !forbiddenType(edge.targetType)) continue
      if (!sourceIn && targetIn) {
        if (isOutputNode(data.nodesById.get(edge.source))) return null
        result.add(edge.source)
        changed = true
      } else {
        if (isOutputNode(data.nodesById.get(edge.target))) return null
        result.add(edge.target)
        changed = true
      }
    }
  }
  return result
}

export function completeGroup(ids, data) {
  const base = new Set()
  for (const value of ids || []) {
    const id = String(value)
    const node = data.nodesById.get(id)
    if (node && !isOutputNode(node)) base.add(id)
  }
  if (!base.size) return null
  const initial = analyzeGroup([...base], data)
  if (!initial.valid && initial.error === t('disconnected')) return null
  const result = closeGroup(base, data)
  if (!result || result.size <= base.size) return null
  const completed = [...result]
  const analysis = analyzeGroup(completed, data)
  if (!analysis.valid) return null
  return { ids: completed, analysis }
}

export function isHeavyNode(node) {
  return HEAVY_NODE.test(String(node?.type || '') + ' ' + String(node?.title || ''))
}

export function candidateSummary(ids, data) {
  const names = []
  for (const id of ids) {
    const node = data.nodesById.get(id)
    const name = node?.title || node?.type || id
    if (name && !names.includes(name)) names.push(name)
  }
  const shown = names.slice(0, 3).join(' + ')
  return names.length > 3 ? shown + ' …' : shown
}

export function buildCandidate(seedId, data) {
  const result = closeGroup([seedId], data)
  if (!result) return null
  const ids = [...result]
  const analysis = analyzeGroup(ids, data)
  if (!analysis.valid) return null
  const heavy = ids.filter((id) => isHeavyNode(data.nodesById.get(id))).length
  if (ids.length < 2 && !heavy) return null
  return {
    key: ids.slice().sort().join(','),
    ids,
    summary: candidateSummary(ids, data),
    detail: isChinese()
      ? `${ids.length} 个节点 · ${analysis.inputs} 输入 / ${analysis.outputs} 输出`
      : `${ids.length} nodes · ${analysis.inputs} in / ${analysis.outputs} out`,
    score: ids.length * 3 + heavy * 2 - analysis.inputs - analysis.outputs
  }
}

export function recommendCandidates(data, occupied) {
  const unique = new Map()
  for (const node of data.nodes) {
    if (isOutputNode(node)) continue
    const candidate = buildCandidate(String(node.id), data)
    if (candidate && !unique.has(candidate.key)) unique.set(candidate.key, candidate)
  }
  const sorted = [...unique.values()].sort((a, b) => b.score - a.score || b.ids.length - a.ids.length)
  const picked = []
  for (const candidate of sorted) {
    if (picked.length >= 3) break
    if (candidate.ids.some((id) => occupied.has(id))) continue
    if (picked.some((other) => candidate.ids.some((id) => other.ids.includes(id)))) continue
    picked.push(candidate)
  }
  return picked
}

export function needsTypedTransport(outputs, inputs) {
  if (outputs.length !== 1 || String(outputs[0].type || '').toUpperCase() !== 'IMAGE') return true
  return inputs.some((binding) => {
    const type = String(binding.type || '').toUpperCase()
    return !!type && type !== 'IMAGE' && !SCALAR_TYPES.has(type)
  })
}
