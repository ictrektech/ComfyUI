// Bind canvas selections to V-Scheduler compute nodes for one queue submission.
(() => {
  const base = '/app/com.ictrek.comfyui/'
  const MAX_OUTPUTS = 8
  const MAX_INPUTS = 64
  const REGION_COLORS = ['#4A90E2', '#38A169', '#D69E2E', '#805AD5', '#E53E3E', '#319795']
  const REMOTE_COMMAND_ID = 'Vos.RemoteSelection.Open'
  const RECOMMEND_COMMAND_ID = 'Vos.RemoteSelection.Recommend'
  const SELECTION_COMMANDS = [REMOTE_COMMAND_ID, RECOMMEND_COMMAND_ID]
  const FORBIDDEN_TYPES = new Set([
    'MODEL', 'CLIP', 'VAE', 'CONDITIONING', 'CONTROL_NET', 'GUIDER', 'SAMPLER', 'SIGMAS',
    'NOISE', 'MODEL_PATCH', 'CLIP_VISION', 'CLIP_VISION_OUTPUT', 'STYLE_MODEL', 'GLIGEN',
    'UPSCALE_MODEL', 'AUDIO_ENCODER', 'AUDIO_ENCODER_OUTPUT'
  ])
  const SCALAR_TYPES = new Set(['INT', 'FLOAT', 'STRING', 'BOOLEAN', 'COMBO'])
  const HEAVY_NODE = /sampler|upscale|vae|encode|decode|checkpoint|model|clip|controlnet|lora|diffusion|adapter|segment|interpolat|noise|guider|scheduler|patch|face|depth|pose|tile|mask/i
  const zh = /^zh(?:[-_]|$)/i.test(navigator.language)
  const words = {
    menu: ['在计算节点执行', 'Run on compute node'],
    noPlacements: ['没有运行中的计算节点', 'No running compute node'],
    failedTitle: ['远程计算失败', 'Remote compute failed'],
    missingTitle: ['远程计算缺少依赖', 'Remote compute is missing dependencies'],
    missingNodes: ['缺少自定义节点', 'Missing custom nodes'],
    missingModels: ['缺少模型', 'Missing models'],
    missingValues: ['缺少选项', 'Missing options'],
    unchanged: ['原画布未改动。', 'The canvas was not changed.'],
    emptySelection: ['选区内没有可执行的节点。', 'The selection has no executable nodes.'],
    disconnected: ['选区包含多个互不相连的节点组，请分别执行。', 'The selection has more than one disconnected group; run them separately.'],
    tooManyOutputs: ['选区输出超过 8 个，请缩小范围。', 'The selection has more than 8 outputs; select fewer nodes.'],
    tooManyInputs: ['选区输入超过 64 个，请缩小范围。', 'The selection has more than 64 inputs; select fewer nodes.'],
    unsupportedType: ['不支持跨计算节点的数据类型：', 'Unsupported boundary data type: '],
    preflightFailed: ['无法检查计算节点：', 'Cannot check the compute node: '],
    queueUnavailable: ['队列接口未就绪。', 'Queue API is not ready.'],
    unreachable: ['无法连接计算节点。', 'Cannot reach the compute node.'],
    noCredentials: ['V-Scheduler 尚未配置。', 'V-Scheduler is not configured.'],
    unknownPlacement: ['计算节点部署已不可用。', 'The compute node deployment is gone.'],
    unknownDeployment: ['计算节点部署已不可用：', 'The compute node deployment is unavailable: '],
    noRegionOutput: ['选区没有连接到下游节点。', 'The selection has no downstream output.'],
    overlappingRegion: ['选区与其他远程选区重叠。', 'The selection overlaps another remote region.'],
    mixedRegion: ['选区跨多个远程绑定，或混合了已绑定和未绑定节点。', 'The selection spans multiple remote bindings or mixes bound and unbound nodes.'],
    toolbarRunOn: ['运行于', 'Run on'],
    toolbarNone: ['不远程执行', 'Do not run remotely'],
    toolbarClear: ['清除绑定', 'Clear binding'],
    toolbarRegion: ['远程选区', 'Remote region'],
    toolbarUnbound: ['未绑定计算节点', 'No compute node'],
    toolbarMixed: ['多个远程绑定', 'Multiple remote bindings'],
    toolbarMissing: ['部署不可用', 'Deployment unavailable'],
    toolbarValid: ['可远程', 'Ready for remote'],
    completeSelection: ['补全选区', 'Complete selection'],
    recommendTitle: ['推荐选区', 'Recommended regions'],
    recommendShow: ['显示标记', 'Show markers'],
    recommendHide: ['隐藏标记', 'Hide markers'],
    recommendEmpty: ['暂无推荐选区', 'No recommended regions'],
    recommendCard: ['推荐', 'Recommended'],
    recommendNodes: ['个节点', 'nodes'],
    sidebarCurrent: ['当前选区', 'Current selection'],
    sidebarRegions: ['已保存的远程选区', 'Saved remote regions'],
    sidebarNoSelection: ['在画布框选节点，或从下方选区列表选择。', 'Select nodes on the canvas, or choose a region below.'],
    sidebarNoRegions: ['还没有保存的远程选区。', 'No saved remote regions yet.'],
    sidebarSelect: ['选择并定位', 'Select and focus'],
    sidebarRemove: ['移除选区', 'Remove region'],
    close: ['关闭', 'Close']
  }
  const t = (key) => words[key][zh ? 0 : 1]
  const app = () => window.comfyAPI?.app?.app
  let placements = []
  let regions = []
  let loadedGraph = null
  let timer
  let registered = false
  let regionSeq = 0
  let toolbarKey = ''
  let toolbar = null
  let overlayFrame = 0
  let recommendations = []
  let recommendVisible = false
  let recommendDirty = true
  let recommendPanelKey = ''
  let recommendPanel = null
  let recommendHoverKey = ''
  let popoverMode = null
  let popoverDismissHooked = false
  let toolboxLabelsHooked = false
  let toolboxLabelFrame = 0
  let toolboxObserver = null
  let graphHooked = false
  let nativeSyncRunning = false
  let preservePopoverOnSelection = false
  let sidebarContainer = null
  let sidebarKey = ''
  let sidebarGraph = null
  const nativeRegionGroups = new Map()
  const nativeGroupFits = new Map()

  function style() {
    if (document.getElementById('vos-remote-style')) return
    const element = document.createElement('style')
    element.id = 'vos-remote-style'
    element.textContent = `
      .vos-remote-dialog { padding: 0; width: min(620px, 92vw); max-height: 80vh; overflow: auto;
        border-radius: 12px; color: var(--fg-color, #e5e5e5); background: var(--comfy-menu-bg, #22242b);
        border: 1px solid var(--border-color, #484e5b); }
      .vos-remote-dialog::backdrop { background: #0007; }
      .vos-remote-dialog header { display: flex; justify-content: space-between; align-items: center;
        gap: 1rem; padding: 12px 16px; border-bottom: 1px solid var(--border-color, #484e5b); }
      .vos-remote-dialog header h2 { margin: 0; font-size: 15px; font-weight: 600; }
      .vos-remote-dialog header button { padding: .1rem .35rem; font-size: 15px; cursor: pointer;
        color: inherit; background: transparent; border: 0; }
      .vos-remote-dialog .body { padding: 12px 16px 16px; font-size: 13px; }
      .vos-remote-dialog h3 { margin: 10px 0 4px; font-size: 13px; }
      .vos-remote-dialog ul { margin: 0; padding-left: 18px; }
      .vos-remote-dialog li { margin: 3px 0; overflow-wrap: anywhere; }
      .vos-remote-dialog p { margin: 8px 0 0; opacity: .75; }
      .vos-remote-popover { position: fixed; z-index: 1600; display: none; box-sizing: border-box;
        color: var(--fg-color, #e5e5e5); background: var(--comfy-menu-bg, #22242b);
        border: 1px solid var(--border-color, #484e5b); border-radius: 12px;
        box-shadow: 0 8px 28px rgba(0, 0, 0, .45); font-size: 13px; }
      .vos-remote-popover.visible { display: flex; }
      .vos-remote-toolbar { align-items: center; gap: 10px; padding: 8px 12px; white-space: nowrap; }
      .vos-remote-toolbar label { display: flex; align-items: center; gap: 6px; }
      .vos-remote-toolbar select { padding: 4px 8px; border-radius: 6px; color: inherit;
        background: var(--comfy-input-bg, #2c2f38); border: 1px solid var(--border-color, #484e5b); }
      .vos-remote-toolbar button { padding: 4px 8px; border-radius: 6px; cursor: pointer;
        color: inherit; background: transparent; border: 1px solid var(--border-color, #484e5b); }
      .vos-remote-toolbar button:disabled { opacity: .45; cursor: default; }
      .vos-remote-toolbar .vos-remote-hint { opacity: .7; max-width: min(480px, 46vw);
        overflow: hidden; text-overflow: ellipsis; }
      .vos-remote-toolbar button[hidden] { display: none; }
      .vos-remote-recommend-panel { flex-direction: column; gap: 10px; padding: 12px;
        width: min(360px, calc(100vw - 16px)); max-height: 55vh; overflow: auto; }
      .vos-remote-recommend-header { display: flex; justify-content: space-between; align-items: center; gap: 10px;
        padding-bottom: 8px; border-bottom: 1px solid var(--border-color, #484e5b); }
      .vos-remote-recommend-heading { display: flex; align-items: center; gap: 6px; min-width: 0; }
      .vos-remote-recommend-heading-icon { color: #f6d365; font-size: 14px; }
      .vos-remote-recommend-header strong { font-size: 13px; font-weight: 600; color: #f6d365; }
      .vos-remote-recommend-count { padding: 1px 6px; border-radius: 999px; font-size: 11px; font-weight: 600;
        line-height: 16px; color: #f6d365; background: rgba(214, 158, 46, .16);
        border: 1px solid rgba(214, 158, 46, .35); }
      .vos-remote-recommend-toggle-button { display: inline-flex; align-items: center; gap: 5px;
        padding: 4px 8px; border-radius: 6px; cursor: pointer; font-size: 11px; line-height: 16px;
        color: inherit; background: var(--comfy-input-bg, #2c2f38);
        border: 1px solid var(--border-color, #484e5b); transition: border-color .15s, background .15s, color .15s; }
      .vos-remote-recommend-toggle-button:hover { border-color: #d69e2e; background: rgba(214, 158, 46, .12); color: #f6d365; }
      .vos-remote-recommend-toggle-button:focus-visible { outline: 2px solid #f6d365; outline-offset: 1px; }
      .vos-remote-recommend-empty { margin: 0; opacity: .7; font-size: 12px; }
      .vos-remote-recommend-card { display: flex; flex-direction: column; gap: 3px; text-align: left;
        padding: 9px 11px; border-radius: 8px; cursor: pointer; color: var(--fg-color, #e5e5e5);
        background: var(--comfy-menu-secondary-bg, var(--comfy-menu-bg, #22242b));
        border: 1px solid var(--border-color, #484e5b); transition: border-color .15s, background .15s; }
      .vos-remote-recommend-card:hover { border-color: #d69e2e; background: rgba(214, 158, 46, .07); }
      .vos-remote-recommend-card:focus-visible { outline: 2px solid #f6d365; outline-offset: 1px; }
      .vos-remote-recommend-card strong { font-size: 12px; font-weight: 600; color: #f6d365; }
      .vos-remote-recommend-card span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
      .vos-remote-recommend-card small { opacity: .7; }
      .vos-remote-side-summary { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; min-width: 0; }
      .vos-remote-side-summary .vos-badge { max-width: 100%; }
      .vos-compute section.vos-remote-section-green {
        border-color: color-mix(in srgb, #6bd06b 35%, var(--vos-border));
        background: color-mix(in srgb, #6bd06b 5%, var(--vos-surface)); }
      .vos-compute section.vos-remote-section-green .vos-section-icon,
      .vos-compute section.vos-remote-section-green .vos-section-label { color: #6bd06b; }
      .vos-compute section.vos-remote-section-blue {
        border-color: color-mix(in srgb, #6aa9ff 35%, var(--vos-border));
        background: color-mix(in srgb, #6aa9ff 5%, var(--vos-surface)); }
      .vos-compute section.vos-remote-section-blue .vos-section-icon,
      .vos-compute section.vos-remote-section-blue .vos-section-label { color: #8ec5ff; }
      .vos-compute section.vos-remote-section-yellow {
        border-color: color-mix(in srgb, #f0ad4e 35%, var(--vos-border));
        background: color-mix(in srgb, #f0ad4e 5%, var(--vos-surface)); }
      .vos-compute section.vos-remote-section-yellow .vos-section-icon,
      .vos-compute section.vos-remote-section-yellow .vos-section-label { color: #f6d365; }
      .vos-remote-side-link { cursor: pointer; }
      .vos-remote-side-link:focus-visible { outline: 2px solid var(--primary, #3b82f6); outline-offset: 1px; }
      .vos-remote-side-link:hover .vos-item-title { color: var(--vos-text); }
    `
    document.head.append(element)
  }

  function dialog(title, lines) {
    style()
    const element = document.createElement('dialog')
    element.className = 'vos-remote-dialog'
    element.setAttribute('aria-label', title)
    const header = document.createElement('header')
    const heading = document.createElement('h2')
    heading.textContent = title
    const close = document.createElement('button')
    close.type = 'button'
    close.textContent = '✕'
    close.setAttribute('aria-label', t('close'))
    close.onclick = () => element.close()
    header.append(heading, close)
    const body = document.createElement('div')
    body.className = 'body'
    for (const entry of lines) {
      if (typeof entry === 'string') {
        const paragraph = document.createElement('p')
        paragraph.textContent = entry
        body.append(paragraph)
      } else {
        const subheading = document.createElement('h3')
        subheading.textContent = entry.title
        const list = document.createElement('ul')
        for (const item of entry.items) {
          const line = document.createElement('li')
          line.textContent = item
          list.append(line)
        }
        body.append(subheading, list)
      }
    }
    element.append(header, body)
    element.addEventListener('click', (event) => {
      if (event.target === element) element.close()
    })
    element.addEventListener('close', () => element.remove())
    document.body.append(element)
    element.showModal()
  }

  function failure(title, message) {
    dialog(title, [String(message)])
  }

  function describePlacementError(code) {
    if (code === 'UNREACHABLE') return t('unreachable')
    if (code === 'UNKNOWN_PLACEMENT') return t('unknownPlacement')
    if (code === 'OPTION') return t('noCredentials')
    return t('preflightFailed') + String(code || '')
  }

  async function refreshPlacements() {
    try {
      const response = await fetch(base + 'compute/selection/placements', { cache: 'no-store' })
      if (response.ok) {
        const rows = await response.json()
        if (Array.isArray(rows)) {
          placements = rows
          toolbarKey = ''
          scheduleOverlay()
        }
      }
    } catch (ignored) {
      // Keep the last list; the menu shows no deployments until a refresh works.
    }
  }

  function graph() {
    return app()?.graph
  }

  function selectedNodes(canvas) {
    const items = canvas?.selectedItems ? [...canvas.selectedItems] : []
    return items.filter((item) => item && item.id != null && typeof item.type === 'string'
      && Array.isArray(item.inputs) && Array.isArray(item.outputs))
      .map((item) => ({
        id: String(item.id),
        title: item.title || item.type,
        output: !!item.constructor?.nodeData?.output_node
      }))
  }

  function executableNodes(nodes) {
    return nodes.filter((node) => !node.output)
  }

  function isLink(value, prompt) {
    return Array.isArray(value) && value.length === 2
      && typeof value[0] === 'string'
      && Number.isInteger(value[1])
      && Object.prototype.hasOwnProperty.call(prompt, value[0])
  }

  function graphNode(nodeId) {
    const graph = app()?.graph
    return graph?.getNodeById?.(Number.isNaN(Number(nodeId)) ? nodeId : Number(nodeId))
      || graph?.getNodeById?.(nodeId)
  }

  function outputType(nodeId, slot) {
    return graphNode(nodeId)?.outputs?.[slot]?.type || null
  }

  function nodeInputType(nodeId, name) {
    const node = graphNode(nodeId)
    const input = node?.inputs?.find((entry) => entry.name === name || entry.widget?.name === name)
    return input?.type || null
  }

  function forbiddenType(type) {
    if (!type || type === '*') return null
    const parts = String(type).split(',').map((part) => part.trim()).filter(Boolean)
    return parts.find((part) => FORBIDDEN_TYPES.has(part)) || null
  }

  function checkType(type) {
    const bad = forbiddenType(type)
    if (bad) throw new Error(t('unsupportedType') + bad)
  }

  function isOutputNode(node) {
    return !!node?.constructor?.nodeData?.output_node
  }

  function allGraphNodes(currentGraph = graph()) {
    if (!currentGraph) return []
    if (Array.isArray(currentGraph._nodes)) return currentGraph._nodes
    if (Array.isArray(currentGraph.nodes)) return currentGraph.nodes
    if (typeof currentGraph.getNodes === 'function') return currentGraph.getNodes()
    return []
  }

  function getGraphLink(currentGraph, id) {
    const links = currentGraph?.links
    if (!links) return null
    if (typeof links.get === 'function') return links.get(id) || links.get(Number(id)) || null
    if (Array.isArray(links)) return links.find((link) => link && (link.id === id || String(link.id) === String(id))) || null
    return links[id] || links[String(id)] || null
  }

  function graphData(currentGraph = graph()) {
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

  function analyzeGroup(ids, data = graphData()) {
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

  function closeGroup(initial, data) {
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

  function completeGroup(ids, data = graphData()) {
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

  function isHeavyNode(node) {
    return HEAVY_NODE.test(String(node?.type || '') + ' ' + String(node?.title || ''))
  }

  function candidateSummary(ids, data) {
    const names = []
    for (const id of ids) {
      const node = data.nodesById.get(id)
      const name = node?.title || node?.type || id
      if (name && !names.includes(name)) names.push(name)
    }
    const shown = names.slice(0, 3).join(' + ')
    return names.length > 3 ? shown + ' …' : shown
  }

  function buildCandidate(seedId, data) {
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
      detail: zh
        ? `${ids.length} 个节点 · ${analysis.inputs} 输入 / ${analysis.outputs} 输出`
        : `${ids.length} nodes · ${analysis.inputs} in / ${analysis.outputs} out`,
      score: ids.length * 3 + heavy * 2 - analysis.inputs - analysis.outputs
    }
  }

  function computeRecommendations(data = graphData()) {
    const unique = new Map()
    for (const node of data.nodes) {
      if (isOutputNode(node)) continue
      const candidate = buildCandidate(String(node.id), data)
      if (candidate && !unique.has(candidate.key)) unique.set(candidate.key, candidate)
    }
    const occupied = new Set(regions.flatMap((region) => region.nodes))
    const sorted = [...unique.values()].sort((a, b) => b.score - a.score || b.ids.length - a.ids.length)
    const picked = []
    for (const candidate of sorted) {
      if (picked.length >= 3) break
      if (candidate.ids.some((id) => occupied.has(id))) continue
      if (picked.some((other) => candidate.ids.some((id) => other.ids.includes(id)))) continue
      picked.push(candidate)
    }
    recommendations = picked
    if (recommendHoverKey && !picked.some((candidate) => candidate.key === recommendHoverKey)) {
      recommendHoverKey = ''
    }
    recommendPanelKey = ''
  }

  function newRegionId(existing = regions) {
    let id
    do {
      id = 'region_' + (++regionSeq)
    } while (existing.some((region) => region.id === id))
    return id
  }

  function nextRegionColor() {
    const used = new Set(regions.map((region) => region.color))
    return REGION_COLORS.find((color) => !used.has(color)) || REGION_COLORS[regions.length % REGION_COLORS.length]
  }

  function normalizeRegions(raw) {
    if (!Array.isArray(raw)) return []
    const seen = new Set()
    const result = []
    for (const entry of raw) {
      if (!entry || typeof entry !== 'object' || !Array.isArray(entry.nodes)) continue
      const nodes = []
      for (const value of entry.nodes) {
        const id = String(value)
        if (seen.has(id) || !graphNode(id) || graphNode(id)?.constructor?.nodeData?.output_node) continue
        seen.add(id)
        nodes.push(id)
      }
      if (!nodes.length) continue
      const id = typeof entry.id === 'string' && entry.id && !result.some((region) => region.id === entry.id)
        ? entry.id : newRegionId(result)
      result.push({
        id,
        nodes,
        deployment_id: typeof entry.deployment_id === 'string' ? entry.deployment_id : '',
        label: typeof entry.label === 'string' ? entry.label : '',
        color: typeof entry.color === 'string' && entry.color
          ? entry.color : REGION_COLORS[result.length % REGION_COLORS.length]
      })
    }
    return result
  }

  function graphGroups(currentGraph) {
    if (Array.isArray(currentGraph?._groups)) return currentGraph._groups
    if (Array.isArray(currentGraph?.groups)) return currentGraph.groups
    const groups = currentGraph?.groups
    return groups && typeof groups[Symbol.iterator] === 'function' ? [...groups] : []
  }

  function graphAddGroup(currentGraph, group) {
    if (typeof currentGraph.add === 'function') {
      currentGraph.add(group)
      return
    }
    currentGraph._groups = currentGraph._groups || []
    currentGraph._groups.push(group)
    group.graph = currentGraph
  }

  function graphRemoveGroup(currentGraph, group) {
    if (typeof currentGraph.remove === 'function') currentGraph.remove(group)
    else if (Array.isArray(currentGraph._groups)) {
      currentGraph._groups = currentGraph._groups.filter((entry) => entry !== group)
    }
  }

  function regionFitKey(region) {
    return region.nodes.slice().sort().join(',')
  }

  function regionGroupTitle(region) {
    const placement = placements.find((entry) => entry.deployment_id === region.deployment_id)
    const label = placement?.label || region.label || t('toolbarUnbound')
    return `${t('toolbarRegion')} · ${label}`
  }

  function regionPlacementLabel(region) {
    const placement = placements.find((entry) => entry.deployment_id === region.deployment_id)
    if (placement) return placement.label
    if (region.deployment_id) {
      return `${region.label || region.deployment_id} (${t('toolbarMissing')})`
    }
    return t('toolbarUnbound')
  }

  function selectedRemoteRegion(canvas) {
    const items = canvas?.selectedItems ? [...canvas.selectedItems] : []
    for (const item of items) {
      const id = item?.flags?.vosRemoteRegionId
      if (typeof id !== 'string') continue
      const region = regions.find((entry) => entry.id === id)
      if (region) return region
    }
    return null
  }

  function selectionContext(canvas) {
    const ids = executableNodes(selectedNodes(canvas)).map((node) => node.id)
    if (ids.length) return { ids, groupRegion: null }
    const region = selectedRemoteRegion(canvas)
    return region ? { ids: [...region.nodes], groupRegion: region } : { ids: [], groupRegion: null }
  }

  function syncNativeGroups() {
    const currentGraph = graph()
    const Group = window.LGraphGroup
    if (!currentGraph || !Group || nativeSyncRunning) return
    nativeSyncRunning = true
    try {
      const groups = graphGroups(currentGraph)
      const groupSet = new Set(groups)
      const byId = new Map()
      for (const group of groups) {
        const id = group?.flags?.vosRemoteRegionId
        if (typeof id === 'string' && id) byId.set(id, group)
      }
      let regionsChanged = false
      for (const [id, group] of [...nativeRegionGroups]) {
        if (!regions.some((region) => region.id === id)) continue
        if (groupSet.has(group) || byId.has(id)) continue
        regions = regions.filter((region) => region.id !== id)
        regionsChanged = true
      }
      let changed = false
      for (const [id, group] of [...nativeRegionGroups]) {
        if (regions.some((region) => region.id === id)) continue
        if (groupSet.has(group)) {
          graphRemoveGroup(currentGraph, group)
          changed = true
        }
        nativeRegionGroups.delete(id)
        nativeGroupFits.delete(id)
      }
      for (const region of regions) {
        const nodes = region.nodes.map(graphNode).filter(Boolean)
        if (!nodes.length) continue
        let group = byId.get(region.id) || null
        if (group && !groupSet.has(group)) group = null
        if (!group) {
          const tracked = nativeRegionGroups.get(region.id)
          if (tracked && groupSet.has(tracked)) group = tracked
        }
        if (!group) {
          group = new Group()
          if (!group.flags) group.flags = {}
          group.flags.vosRemoteRegionId = region.id
          group.title = regionGroupTitle(region)
          if (region.color) group.color = region.color
          if (typeof group.resizeTo === 'function') group.resizeTo(nodes, 20)
          graphAddGroup(currentGraph, group)
          if (typeof group.recomputeInsideNodes === 'function') group.recomputeInsideNodes()
          nativeRegionGroups.set(region.id, group)
          nativeGroupFits.set(region.id, regionFitKey(region))
          changed = true
          continue
        }
        if (!group.flags) group.flags = { vosRemoteRegionId: region.id }
        else if (group.flags.vosRemoteRegionId !== region.id) {
          group.flags.vosRemoteRegionId = region.id
          changed = true
        }
        const title = regionGroupTitle(region)
        if (group.title !== title) {
          group.title = title
          changed = true
        }
        const fitKey = regionFitKey(region)
        const previousFit = nativeGroupFits.get(region.id)
        if (previousFit === undefined) {
          nativeGroupFits.set(region.id, fitKey)
        } else if (previousFit !== fitKey) {
          if (typeof group.resizeTo === 'function') group.resizeTo(nodes, 20)
          if (typeof group.recomputeInsideNodes === 'function') group.recomputeInsideNodes()
          nativeGroupFits.set(region.id, fitKey)
          changed = true
        }
        nativeRegionGroups.set(region.id, group)
      }
      if (changed) {
        app()?.canvas?.setDirty?.(true, true)
        currentGraph.change?.()
        const tracker = app()?.extensionManager?.workflow?.activeWorkflow?.changeTracker
        tracker?.captureCanvasState?.()
      }
      if (regionsChanged) persistRegions()
    } finally {
      nativeSyncRunning = false
    }
  }

  function loadRegions(force = false) {
    const currentGraph = graph()
    if (!currentGraph || (!force && currentGraph === loadedGraph)) return
    if (currentGraph !== loadedGraph) {
      nativeRegionGroups.clear()
      nativeGroupFits.clear()
    }
    loadedGraph = currentGraph
    regions = normalizeRegions(currentGraph.extra?.vosRemoteRegions)
    toolbarKey = ''
    recommendDirty = true
  }

  function persistRegions() {
    const currentGraph = graph()
    if (!currentGraph) return
    currentGraph.extra = {
      ...(currentGraph.extra || {}),
      vosRemoteRegions: regions.map((region) => ({
        id: region.id,
        nodes: [...region.nodes],
        deployment_id: region.deployment_id,
        label: region.label,
        color: region.color
      }))
    }
    currentGraph.change?.()
    app()?.canvas?.setDirty?.(true, true)
    const tracker = app()?.extensionManager?.workflow?.activeWorkflow?.changeTracker
    tracker?.captureCanvasState?.()
    recommendDirty = true
  }

  function findRegionForSelection(ids) {
    if (!ids.length) return { state: 'none', region: null }
    const touched = regions.filter((region) => region.nodes.some((id) => ids.includes(id)))
    if (!touched.length) return { state: 'new', region: null }
    if (touched.length > 1) return { state: 'mixed', region: null }
    const region = touched[0]
    if (!ids.every((id) => region.nodes.includes(id))) return { state: 'mixed', region: null }
    return { state: 'region', region }
  }

  function removeRegion(regionId) {
    regions = regions.filter((region) => region.id !== regionId)
  }

  function updateRegionPlacement(region, placement) {
    region.deployment_id = placement.deployment_id
    region.label = placement.label
  }

  function assignSelection(nodes, placement) {
    const ids = executableNodes(nodes).map((node) => node.id)
    if (!ids.length) throw new Error(t('emptySelection'))
    const info = findRegionForSelection(ids)
    if (info.state === 'mixed') throw new Error(t('mixedRegion'))
    if (info.state === 'region') {
      if (placement) updateRegionPlacement(info.region, placement)
      else removeRegion(info.region.id)
    } else if (placement) {
      regions.push({
        id: newRegionId(),
        nodes: ids,
        deployment_id: placement.deployment_id,
        label: placement.label,
        color: nextRegionColor()
      })
    }
    persistRegions()
    toolbarKey = ''
    updateOverlay()
  }

  function selectNodeIds(ids, preservePopover = false) {
    const nodes = ids.map(graphNode).filter(Boolean)
    if (!nodes.length) return
    const canvas = app()?.canvas
    preservePopoverOnSelection = preservePopover
    try {
      if (canvas?.selectItems) canvas.selectItems(nodes)
      else if (canvas) canvas.selectedItems = new Set(nodes)
    } finally {
      preservePopoverOnSelection = false
    }
    toolbarKey = ''
    scheduleOverlay()
  }

  function ensureToolbar() {
    if (toolbar) return toolbar
    toolbar = document.createElement('div')
    toolbar.className = 'vos-remote-popover vos-remote-toolbar'
    const count = document.createElement('span')
    const label = document.createElement('label')
    const labelText = document.createElement('span')
    labelText.textContent = t('toolbarRunOn')
    const select = document.createElement('select')
    select.setAttribute('aria-label', t('toolbarRunOn'))
    const hint = document.createElement('span')
    hint.className = 'vos-remote-hint'
    const complete = document.createElement('button')
    complete.type = 'button'
    complete.textContent = t('completeSelection')
    complete.hidden = true
    const clear = document.createElement('button')
    clear.type = 'button'
    clear.textContent = t('toolbarClear')
    label.append(labelText, select)
    toolbar.append(count, label, hint, complete, clear)
    toolbar.vosCount = count
    toolbar.vosSelect = select
    toolbar.vosHint = hint
    toolbar.vosComplete = complete
    toolbar.vosClear = clear
    for (const type of ['pointerdown', 'mousedown', 'click']) {
      toolbar.addEventListener(type, (event) => event.stopPropagation())
    }
    select.addEventListener('change', () => {
      const canvas = app()?.canvas
      const context = selectionContext(canvas)
      const ids = context.ids
      if (!ids.length) return
      const info = context.groupRegion
        ? { state: 'region', region: context.groupRegion } : findRegionForSelection(ids)
      if (info.state === 'mixed' || info.state === 'none') return
      if (info.state === 'new' && !analyzeGroup(ids).valid) return
      const placement = placements.find((entry) => entry.deployment_id === select.value) || null
      try {
        if (info.state === 'region') {
          if (placement) updateRegionPlacement(info.region, placement)
          else removeRegion(info.region.id)
          persistRegions()
        } else if (placement) {
          regions.push({
            id: newRegionId(), nodes: ids, deployment_id: placement.deployment_id,
            label: placement.label, color: nextRegionColor()
          })
          persistRegions()
        }
      } catch (error) {
        failure(t('failedTitle'), error?.message || String(error))
      }
      toolbarKey = ''
      updateOverlay()
    })
    complete.addEventListener('click', () => {
      const canvas = app()?.canvas
      const ids = executableNodes(selectedNodes(canvas)).map((node) => node.id)
      const completion = completeGroup(ids)
      if (!completion) return
      selectNodeIds(completion.ids, true)
    })
    clear.addEventListener('click', () => {
      const canvas = app()?.canvas
      const context = selectionContext(canvas)
      const info = context.groupRegion
        ? { state: 'region', region: context.groupRegion }
        : findRegionForSelection(context.ids)
      if (info.state !== 'region') return
      removeRegion(info.region.id)
      persistRegions()
      toolbarKey = ''
      updateOverlay()
    })
    document.body.append(toolbar)
    return toolbar
  }

  function placePopover(element, measure = false) {
    const canvas = app()?.canvas
    const nodes = selectionContext(canvas).ids.map(graphNode).filter(Boolean)
    const bounds = nodesBounds(nodes)
    const rect = canvas?.canvas?.getBoundingClientRect?.()
    if (!bounds || !rect) return
    if (measure || !element.__vosPopoverSize) {
      element.__vosPopoverSize = {
        width: element.offsetWidth || 320,
        height: element.offsetHeight || 60
      }
    }
    const scale = canvas.ds?.scale || 1
    const offset = canvas.ds?.offset || [0, 0]
    const left = rect.left + (bounds.minX + offset[0]) * scale
    const right = rect.left + (bounds.maxX + offset[0]) * scale
    const top = rect.top + (bounds.minY + offset[1]) * scale
    const bottom = rect.top + (bounds.maxY + offset[1]) * scale
    const viewportWidth = window.innerWidth || 1200
    const viewportHeight = window.innerHeight || 800
    const { width, height } = element.__vosPopoverSize
    const margin = 8
    const x = Math.min(Math.max((left + right) / 2 - width / 2, margin), Math.max(margin, viewportWidth - width - margin))
    let y = bottom + 12
    if (y + height > viewportHeight - margin) y = Math.max(margin, top - height - 56)
    y = Math.min(y, Math.max(margin, viewportHeight - height - margin))
    element.style.left = `${x}px`
    element.style.top = `${y}px`
  }

  function closePopover() {
    if (!popoverMode) return
    popoverMode = null
    toolbarKey = ''
    recommendPanelKey = ''
    updateOverlay()
  }

  function togglePopover(mode) {
    popoverMode = popoverMode === mode ? null : mode
    toolbarKey = ''
    recommendPanelKey = ''
    updateOverlay()
  }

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
    if (toolboxLabelFrame) return
    const raf = window.requestAnimationFrame || ((callback) => setTimeout(callback, 16))
    toolboxLabelFrame = raf(() => {
      toolboxLabelFrame = 0
      decorateToolboxLabels()
    })
  }

  function hookToolboxLabels() {
    if (toolboxLabelsHooked) return
    toolboxLabelsHooked = true
    if (typeof document.querySelectorAll === 'function') scheduleToolboxLabels()
    if (typeof MutationObserver === 'function') {
      toolboxObserver = new MutationObserver(scheduleToolboxLabels)
      toolboxObserver.observe(document.body, { childList: true, subtree: true })
    }
  }

  function hookPopoverDismiss() {
    if (popoverDismissHooked) return
    popoverDismissHooked = true
    if (typeof document.addEventListener !== 'function') return
    document.addEventListener('pointerdown', (event) => {
      if (!popoverMode) return
      const target = event.target
      if (toolbar?.contains?.(target)) return
      if (recommendPanel?.contains?.(target)) return
      if (target?.closest?.('.selection-toolbox')) return
      closePopover()
    }, true)
    document.addEventListener('keydown', (event) => {
      if (event.key === 'Escape' && popoverMode) closePopover()
    }, true)
  }

  function selectionDetails(canvas) {
    const context = selectionContext(canvas)
    const ids = context.ids
    if (!ids.length) return { context, ids, info: null, analysis: null, completion: null }
    const info = context.groupRegion
      ? { state: 'region', region: context.groupRegion } : findRegionForSelection(ids)
    let analysis = null
    let completion = null
    if (info.state === 'new') {
      const data = graphData()
      analysis = analyzeGroup(ids, data)
      if (!analysis.valid) completion = completeGroup(ids, data)
    }
    return { context, ids, info, analysis, completion }
  }

  function renderToolbar() {
    if (popoverMode !== 'remote') {
      if (toolbar) toolbar.classList.remove('visible')
      return
    }
    const canvas = app()?.canvas
    const details = selectionDetails(canvas)
    const { ids, info, analysis, completion } = details
    if (!ids.length) {
      popoverMode = null
      if (toolbar) toolbar.classList.remove('visible')
      toolbarKey = ''
      return
    }
    ensureToolbar()
    const key = ids.join(',') + '|' + info.state + '|' + (info.region?.id || '') + '|'
      + (info.region?.deployment_id || '') + '|' + (info.region?.label || '') + '|'
      + placements.map((placement) => placement.deployment_id + ':' + placement.label).join(',') + '|'
      + (analysis ? `${analysis.valid}:${analysis.error}:${analysis.inputs}:${analysis.outputs}` : '') + '|'
      + (completion ? completion.ids.slice().sort().join(',') : '')
    if (key === toolbarKey) {
      toolbar.classList.add('visible')
      placePopover(toolbar, false)
      return
    }
    toolbarKey = key
    toolbar.classList.add('visible')
    toolbar.vosCount.textContent = zh ? `已选 ${ids.length} 个节点` : `${ids.length} nodes selected`
    const options = []
    const none = document.createElement('option')
    none.value = ''
    none.textContent = t('toolbarNone')
    options.push(none)
    for (const placement of placements) {
      const option = document.createElement('option')
      option.value = placement.deployment_id
      option.textContent = placement.label
      options.push(option)
    }
    if (info.region?.deployment_id && !placements.some((p) => p.deployment_id === info.region.deployment_id)) {
      const option = document.createElement('option')
      option.value = info.region.deployment_id
      option.textContent = `${info.region.label || info.region.deployment_id} (${t('toolbarMissing')})`
      options.push(option)
    }
    toolbar.vosSelect.replaceChildren(...options)
    toolbar.vosComplete.hidden = !completion
    toolbar.vosComplete.disabled = !completion
    if (completion) {
      toolbar.vosComplete.title = zh
        ? `补全为 ${completion.ids.length} 个节点的选区`
        : `Complete selection to ${completion.ids.length} nodes`
    }
    if (info.state === 'mixed') {
      toolbar.vosSelect.disabled = true
      toolbar.vosSelect.value = ''
      toolbar.vosHint.textContent = t('mixedRegion')
      toolbar.vosClear.disabled = true
    } else if (info.state === 'new' && analysis && !analysis.valid) {
      toolbar.vosSelect.disabled = true
      toolbar.vosSelect.value = ''
      toolbar.vosHint.textContent = analysis.error
      toolbar.vosHint.title = analysis.error
      toolbar.vosClear.disabled = true
    } else {
      toolbar.vosSelect.disabled = false
      toolbar.vosSelect.value = info.region?.deployment_id || ''
      if (info.state === 'new') {
        const counts = zh
          ? `${analysis.inputs} 输入 / ${analysis.outputs} 输出`
          : `${analysis.inputs} in / ${analysis.outputs} out`
        toolbar.vosHint.textContent = `${t('toolbarUnbound')} · ${t('toolbarValid')} · ${counts}`
      } else {
        toolbar.vosHint.textContent = ''
      }
      toolbar.vosHint.title = toolbar.vosHint.textContent
      toolbar.vosClear.disabled = info.state !== 'region'
    }
    placePopover(toolbar, true)
  }

  function nodesBounds(nodes) {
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

  function drawRecommendations(ctx) {
    if (!recommendVisible || !recommendations.length || !ctx) return
    const canvas = app()?.canvas
    if (canvas?.graph && canvas.graph !== graph()) return
    const scale = canvas?.ds?.scale || 1
    const lineWidth = 2 / scale
    for (const candidate of recommendations) {
      const nodes = candidate.ids.map(graphNode).filter(Boolean)
      const bounds = nodesBounds(nodes)
      if (!bounds) continue
      const pad = 16
      const x = bounds.minX - pad
      const y = bounds.minY - pad
      const width = bounds.maxX - bounds.minX + pad * 2
      const height = bounds.maxY - bounds.minY + pad * 2
      const active = recommendHoverKey === candidate.key
      ctx.save()
      ctx.beginPath()
      if (typeof ctx.roundRect === 'function') ctx.roundRect(x, y, width, height, 10)
      else ctx.rect(x, y, width, height)
      ctx.fillStyle = active ? 'rgba(214, 158, 46, 0.12)' : 'rgba(214, 158, 46, 0.04)'
      ctx.fill()
      ctx.setLineDash([8 / scale, 6 / scale])
      ctx.lineWidth = lineWidth
      ctx.strokeStyle = active ? '#f6d365' : '#d69e2e'
      ctx.stroke()
      const label = `${t('recommendTitle')} · ${candidate.ids.length} ${t('recommendNodes')}`
      ctx.font = '11px sans-serif'
      const textWidth = ctx.measureText ? ctx.measureText(label).width : label.length * 6
      const pillWidth = Math.min(textWidth + 16, width)
      const pillHeight = 18
      const pillY = y - pillHeight - 2
      ctx.beginPath()
      if (typeof ctx.roundRect === 'function') ctx.roundRect(x, pillY, pillWidth, pillHeight, 6)
      else ctx.rect(x, pillY, pillWidth, pillHeight)
      ctx.fillStyle = active ? '#f6d365' : '#8a6a12'
      ctx.fill()
      ctx.fillStyle = active ? '#22242b' : '#fff'
      ctx.textBaseline = 'middle'
      ctx.textAlign = 'left'
      ctx.fillText(label, x + 8, pillY + pillHeight / 2 + 1)
      ctx.restore()
    }
  }

  function ensureRecommendUI() {
    if (recommendPanel) return
    recommendPanel = document.createElement('div')
    recommendPanel.className = 'vos-remote-popover vos-remote-recommend-panel'
    for (const type of ['pointerdown', 'mousedown', 'click']) {
      recommendPanel.addEventListener(type, (event) => event.stopPropagation())
    }
    document.body.append(recommendPanel)
  }

  function centerNodes(nodes) {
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

  function selectCandidate(candidate) {
    const nodes = candidate.ids.map(graphNode).filter(Boolean)
    popoverMode = null
    toolbarKey = ''
    recommendPanelKey = ''
    selectNodeIds(candidate.ids)
    centerNodes(nodes)
  }

  function toggleRecommendMarkers() {
    recommendVisible = !recommendVisible
    recommendHoverKey = ''
    recommendPanelKey = ''
    app()?.canvas?.setDirty?.(true, true)
    updateOverlay()
  }

  function buildRecommendHeader() {
    const header = document.createElement('div')
    header.className = 'vos-remote-recommend-header'
    const heading = document.createElement('div')
    heading.className = 'vos-remote-recommend-heading'
    const icon = document.createElement('i')
    icon.className = 'icon-[lucide--sparkles] vos-remote-recommend-heading-icon'
    const title = document.createElement('strong')
    title.textContent = t('recommendTitle')
    const count = document.createElement('span')
    count.className = 'vos-remote-recommend-count'
    count.textContent = String(recommendations.length)
    heading.append(icon, title, count)
    const toggle = document.createElement('button')
    toggle.type = 'button'
    toggle.className = 'vos-remote-recommend-toggle-button'
    const toggleIcon = document.createElement('i')
    toggleIcon.className = recommendVisible ? 'icon-[lucide--eye-off]' : 'icon-[lucide--eye]'
    const toggleLabel = document.createElement('span')
    toggleLabel.textContent = recommendVisible ? t('recommendHide') : t('recommendShow')
    toggle.title = toggleLabel.textContent
    toggle.setAttribute('aria-label', toggleLabel.textContent)
    toggle.append(toggleIcon, toggleLabel)
    toggle.addEventListener('click', (event) => {
      event.preventDefault()
      event.stopPropagation()
      toggleRecommendMarkers()
    })
    header.append(heading, toggle)
    return header
  }

  function renderRecommendUI() {
    if (popoverMode !== 'recommend') {
      if (recommendPanel) {
        recommendPanel.classList.remove('visible')
        if (recommendPanel.children.length) recommendPanel.replaceChildren()
      }
      recommendPanelKey = ''
      return
    }
    ensureRecommendUI()
    recommendPanel.classList.add('visible')
    const key = recommendations.length
      ? `${recommendVisible}|` + recommendations.map((candidate) => candidate.key).join('|')
      : `empty|${recommendVisible}`
    let rebuilt = false
    if (key !== recommendPanelKey) {
      recommendPanelKey = key
      rebuilt = true
      const header = buildRecommendHeader()
      if (!recommendations.length) {
        const empty = document.createElement('p')
        empty.className = 'vos-remote-recommend-empty'
        empty.textContent = t('recommendEmpty')
        recommendPanel.replaceChildren(header, empty)
      } else {
        const cards = recommendations.map((candidate, index) => {
          const card = document.createElement('button')
          card.type = 'button'
          card.className = 'vos-remote-recommend-card'
          const cardTitle = document.createElement('strong')
          cardTitle.textContent = `${t('recommendCard')} ${index + 1} · ${candidate.ids.length} ${t('recommendNodes')}`
          const summary = document.createElement('span')
          summary.textContent = candidate.summary
          const detail = document.createElement('small')
          detail.textContent = candidate.detail
          card.append(cardTitle, summary, detail)
          card.addEventListener('click', (event) => {
            event.preventDefault()
            event.stopPropagation()
            selectCandidate(candidate)
          })
          card.addEventListener('mouseenter', () => {
            recommendHoverKey = candidate.key
            app()?.canvas?.setDirty?.(true, true)
          })
          card.addEventListener('mouseleave', () => {
            if (recommendHoverKey !== candidate.key) return
            recommendHoverKey = ''
            app()?.canvas?.setDirty?.(true, true)
          })
          return card
        })
        recommendPanel.replaceChildren(header, ...cards)
      }
    }
    placePopover(recommendPanel, rebuilt)
  }

  function sideIcon(className, iconName) {
    const icon = document.createElement('i')
    icon.className = `${className} icon-[lucide--${iconName}]`
    icon.setAttribute('aria-hidden', 'true')
    return icon
  }

  function sideBadge(text, tone = '', state = false) {
    const badge = document.createElement('span')
    badge.className = 'vos-badge' + (state ? ' vos-state' : '') + (tone ? ` vos-tone-${tone}` : '')
    badge.textContent = text
    badge.title = text
    return badge
  }

  function sideSection(title, iconName, count, tone = '') {
    const box = document.createElement('section')
    if (tone) box.className = `vos-remote-section-${tone}`
    const heading = document.createElement('h3')
    const group = document.createElement('span')
    group.className = 'vos-section-title'
    group.append(sideIcon('vos-section-icon', iconName))
    const label = document.createElement('span')
    label.className = 'vos-section-label'
    label.textContent = title
    group.append(label)
    if (count) group.append(sideBadge(String(count)))
    heading.append(group)
    box.append(heading)
    return { box, heading, group }
  }

  function sideButton(className, iconName, label, onClick) {
    const button = document.createElement('button')
    button.type = 'button'
    if (className) button.className = className
    const text = document.createElement('span')
    text.textContent = label
    button.append(sideIcon('vos-icon', iconName), text)
    button.title = label
    button.setAttribute('aria-label', label)
    if (onClick) button.onclick = onClick
    return button
  }

  function sideDetail(text, title = text) {
    const detail = document.createElement('div')
    detail.className = 'vos-item-detail'
    detail.textContent = text
    detail.title = title
    return detail
  }

  function sideEmpty(text) {
    const empty = document.createElement('div')
    empty.className = 'vos-empty'
    empty.textContent = text
    return empty
  }

  function sideSelect(labelText, options, value, disabled, onChange) {
    const label = document.createElement('label')
    label.textContent = labelText
    const select = document.createElement('select')
    select.setAttribute('aria-label', labelText)
    for (const [optionValue, text] of options) {
      const option = document.createElement('option')
      option.value = optionValue
      option.textContent = text
      select.append(option)
    }
    select.value = value
    select.disabled = !!disabled
    if (onChange) select.addEventListener('change', () => onChange(select.value))
    label.append(select)
    return label
  }

  function placementOptions(includeNone, current) {
    const options = []
    if (includeNone) options.push(['', t('toolbarNone')])
    for (const placement of placements) {
      options.push([placement.deployment_id, placement.label])
    }
    if (current?.deployment_id && !placements.some((entry) => entry.deployment_id === current.deployment_id)) {
      options.push([current.deployment_id,
        `${current.label || current.deployment_id} (${t('toolbarMissing')})`])
    }
    return options
  }

  function applyCurrentPlacement(value) {
    const details = selectionDetails(app()?.canvas)
    const info = details.info
    if (!info || info.state === 'none' || info.state === 'mixed') return
    if (info.state === 'new' && !details.analysis?.valid) return
    const placement = placements.find((entry) => entry.deployment_id === value) || null
    if (info.state === 'new' && !placement) return
    const ids = info.state === 'region' ? info.region.nodes : details.ids
    const nodes = ids.map(graphNode).filter(Boolean)
    try {
      assignSelection(nodes, placement)
    } catch (error) {
      failure(t('failedTitle'), error?.message || String(error))
    }
  }

  function rebindRegion(region, value) {
    const placement = placements.find((entry) => entry.deployment_id === value)
    if (!placement) return
    updateRegionPlacement(region, placement)
    persistRegions()
    toolbarKey = ''
    updateOverlay()
  }

  function removeSavedRegion(region) {
    removeRegion(region.id)
    persistRegions()
    toolbarKey = ''
    updateOverlay()
  }

  function focusRegion(region) {
    const nodes = region.nodes.map(graphNode).filter(Boolean)
    if (!nodes.length) return
    selectNodeIds(region.nodes)
    centerNodes(nodes)
  }

  function sidebarKeyFor(details) {
    const info = details.info
    return [
      details.ids.join(','),
      info?.state || 'none',
      info?.region?.id || '',
      info?.region?.deployment_id || '',
      info?.region?.label || '',
      details.analysis
        ? `${details.analysis.valid}|${details.analysis.error || ''}|${details.analysis.inputs}|${details.analysis.outputs}`
        : '',
      details.completion ? details.completion.ids.slice().sort().join(',') : '',
      placements.map((entry) => `${entry.deployment_id}:${entry.label}`).join('|'),
      regions.map((region) => `${region.id}:${region.nodes.join(',')}:${region.deployment_id}:${region.label}`).join('|'),
      recommendations.map((candidate) => `${candidate.key}:${candidate.ids.length}:${candidate.summary}:${candidate.detail}`).join('|'),
      recommendVisible ? '1' : '0'
    ].join('\n')
  }

  function renderSidebar() {
    if (!sidebarContainer || sidebarContainer.isConnected === false) return
    if (loadedGraph !== sidebarGraph) {
      sidebarGraph = loadedGraph
      sidebarKey = ''
    }
    const details = selectionDetails(app()?.canvas)
    const key = sidebarKeyFor(details)
    if (key === sidebarKey) return
    sidebarKey = key
    const boxes = []

    const current = sideSection(t('sidebarCurrent'), 'mouse-pointer-click', details.ids.length || null, 'green')
    if (!details.ids.length) {
      current.box.append(sideEmpty(t('sidebarNoSelection')))
    } else {
      const info = details.info
      const summary = document.createElement('div')
      summary.className = 'vos-remote-side-summary'
      let detailText = ''
      if (info.state === 'mixed') {
        summary.append(sideBadge(t('toolbarMixed'), 'danger', true))
        detailText = t('mixedRegion')
      } else if (info.state === 'new' && details.analysis && !details.analysis.valid) {
        summary.append(sideBadge(zh ? '选区不合法' : 'Invalid selection', 'danger', true))
        detailText = details.analysis.error
      } else if (info.state === 'new') {
        summary.append(sideBadge(t('toolbarValid'), 'ok', true))
        detailText = zh
          ? `${details.analysis.inputs} 输入 / ${details.analysis.outputs} 输出`
          : `${details.analysis.inputs} in / ${details.analysis.outputs} out`
      } else {
        const placement = placements.find((entry) => entry.deployment_id === info.region.deployment_id)
        if (!placement) {
          summary.append(sideBadge(t('toolbarMissing'), 'danger', true))
        } else {
          summary.append(sideBadge(t('toolbarValid'), 'ok', true))
        }
        detailText = `${t('toolbarRunOn')} ${regionPlacementLabel(info.region)}`
      }
      current.box.append(summary)
      if (detailText) current.box.append(sideDetail(detailText))
      if (info.state !== 'mixed'
        && !(info.state === 'new' && details.analysis && !details.analysis.valid)) {
        const options = placementOptions(true, info.region)
        const value = info.region?.deployment_id || ''
        current.box.append(sideSelect(t('toolbarRunOn'), options, value, false, applyCurrentPlacement))
      }
      const actions = document.createElement('div')
      actions.className = 'row'
      if (details.completion) {
        actions.append(sideButton('primary', 'check', t('completeSelection'), () => {
          selectNodeIds(details.completion.ids, true)
        }))
      }
      if (info.state === 'region') {
        actions.append(sideButton('danger', 'x', t('toolbarClear'), () => {
          removeSavedRegion(info.region)
        }))
      }
      if (actions.children.length) current.box.append(actions)
    }
    boxes.push(current.box)

    const saved = sideSection(t('sidebarRegions'), 'workflow', regions.length, 'blue')
    if (!regions.length) {
      saved.box.append(sideEmpty(t('sidebarNoRegions')))
    } else {
      const list = document.createElement('div')
      list.className = 'vos-list'
      for (const region of regions) {
        const card = document.createElement('div')
        card.className = 'vos-item vos-deployment vos-remote-side-region vos-remote-side-link'
        card.setAttribute('role', 'button')
        card.setAttribute('tabindex', '0')
        card.setAttribute('aria-label', t('sidebarSelect'))
        card.onclick = (event) => {
          if (event?.target?.closest?.('button, select, label, option')) return
          focusRegion(region)
        }
        card.onkeydown = (event) => {
          if (event.target !== card || (event.key !== 'Enter' && event.key !== ' ')) return
          event.preventDefault()
          focusRegion(region)
        }
        const line = document.createElement('div')
        line.className = 'vos-item-line'
        const title = regionGroupTitle(region)
        const name = document.createElement('span')
        name.className = 'vos-item-title'
        name.textContent = title
        name.title = title
        line.append(name, sideBadge(`${region.nodes.length} ${t('recommendNodes')}`))
        const nodeSummary = region.nodes.map((id) => {
          const node = graphNode(id)
          return node?.title || ('#' + id)
        }).join(' · ')
        const select = sideSelect(t('toolbarRunOn'), placementOptions(false, region),
          region.deployment_id || '', !placements.length, (value) => rebindRegion(region, value))
        const actions = document.createElement('div')
        actions.className = 'vos-item-actions'
        actions.append(sideButton('danger', 'trash-2', t('sidebarRemove'), () => removeSavedRegion(region)))
        card.append(line, sideDetail(nodeSummary), select, actions)
        list.append(card)
      }
      saved.box.append(list)
    }
    boxes.push(saved.box)

    const rec = sideSection(t('recommendTitle'), 'sparkles', recommendations.length, 'yellow')
    const toggle = sideButton('', recommendVisible ? 'eye-off' : 'eye',
      recommendVisible ? t('recommendHide') : t('recommendShow'), toggleRecommendMarkers)
    rec.heading.append(toggle)
    if (!recommendations.length) {
      rec.box.append(sideEmpty(t('recommendEmpty')))
    } else {
      const list = document.createElement('div')
      list.className = 'vos-list'
      recommendations.forEach((candidate, index) => {
        const card = document.createElement('div')
        card.className = 'vos-item vos-deployment vos-remote-side-recommend vos-remote-side-link'
        card.setAttribute('role', 'button')
        card.setAttribute('tabindex', '0')
        card.setAttribute('aria-label', t('sidebarSelect'))
        card.onclick = () => selectCandidate(candidate)
        card.onkeydown = (event) => {
          if (event.key !== 'Enter' && event.key !== ' ') return
          event.preventDefault()
          selectCandidate(candidate)
        }
        const line = document.createElement('div')
        line.className = 'vos-item-line'
        const name = document.createElement('span')
        name.className = 'vos-item-title'
        name.textContent = `${t('recommendCard')} ${index + 1} · ${candidate.ids.length} ${t('recommendNodes')}`
        name.title = name.textContent
        line.append(name)
        card.append(line, sideDetail(candidate.summary), sideDetail(candidate.detail))
        list.append(card)
      })
      rec.box.append(list)
    }
    boxes.push(rec.box)
    sidebarContainer.replaceChildren(...boxes)
  }

  function mountSidebar(container) {
    sidebarContainer = container
    sidebarKey = ''
    sidebarGraph = loadedGraph
    loadRegions()
    if (recommendDirty) {
      recommendDirty = false
      computeRecommendations()
      app()?.canvas?.setDirty?.(true, true)
    }
    renderSidebar()
    refreshPlacements()
  }

  function unmountSidebar(container) {
    if (container && sidebarContainer !== container) return
    sidebarContainer = null
    sidebarKey = ''
  }

  function updateOverlay() {
    loadRegions()
    syncNativeGroups()
    if (recommendDirty) {
      recommendDirty = false
      computeRecommendations()
      app()?.canvas?.setDirty?.(true, true)
    }
    renderToolbar()
    renderRecommendUI()
    renderSidebar()
  }

  function scheduleOverlay() {
    if (overlayFrame) return
    const raf = window.requestAnimationFrame || ((callback) => setTimeout(callback, 16))
    overlayFrame = raf(() => {
      overlayFrame = 0
      updateOverlay()
    })
  }

  function hookCanvas() {
    const canvas = app()?.canvas
    if (!canvas || canvas.__vosRemoteHooked) return !!canvas
    canvas.__vosRemoteHooked = true
    const previousSelection = canvas.onSelectionChange
    canvas.onSelectionChange = function (...args) {
      const result = previousSelection?.apply(this, args)
      if (popoverMode && !preservePopoverOnSelection) popoverMode = null
      toolbarKey = ''
      recommendPanelKey = ''
      scheduleOverlay()
      return result
    }
    const previousRender = canvas.onRender
    canvas.onRender = function (...args) {
      const result = previousRender?.apply(this, args)
      scheduleOverlay()
      return result
    }
    const previousDrawBackground = canvas.onDrawBackground
    canvas.onDrawBackground = function (ctx, area) {
      const result = previousDrawBackground?.apply(this, arguments)
      drawRecommendations(ctx)
      return result
    }
    scheduleOverlay()
    return true
  }

  function hookCanvasWithRetry() {
    if (hookCanvas()) return
    let tries = 0
    const poll = setInterval(() => {
      if (hookCanvas() || ++tries > 120) clearInterval(poll)
    }, 250)
  }

  function hookGraphEvents() {
    if (graphHooked) return true
    const api = window.comfyAPI?.api?.api
    if (!api?.addEventListener) return false
    api.addEventListener('graphChanged', () => {
      recommendDirty = true
      toolbarKey = ''
      scheduleOverlay()
    })
    graphHooked = true
    return true
  }

  function needsTypedTransport(outputs, inputs) {
    if (outputs.length !== 1 || String(outputs[0].type || '').toUpperCase() !== 'IMAGE') return true
    return inputs.some((binding) => {
      const type = String(binding.type || '').toUpperCase()
      return !!type && type !== 'IMAGE' && !SCALAR_TYPES.has(type)
    })
  }

  function rewriteRegions(prompt) {
    if (!prompt || typeof prompt !== 'object') throw new Error(t('emptySelection'))
    loadRegions(true)
    const states = []
    const ownerByNode = new Map()
    let proxyId = 1
    for (const key of Object.keys(prompt)) {
      const number = Number(key)
      if (Number.isInteger(number) && number >= proxyId) proxyId = number + 1
    }
    for (const region of regions) {
      const placement = placements.find((entry) => entry.deployment_id === region.deployment_id)
      if (!placement) throw new Error(t('unknownDeployment') + (region.label || region.deployment_id))
      const selected = new Set()
      for (const id of region.nodes) {
        if (!Object.prototype.hasOwnProperty.call(prompt, id)) continue
        if (graphNode(id)?.constructor?.nodeData?.output_node) continue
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
    for (const state of states) for (const id of state.selected) stateByNode.set(id, state)
    const addOutput = (state, sourceId, slot) => {
      const key = sourceId + ':' + slot
      if (state.outputMap.has(key)) return state.outputMap.get(key)
      if (state.outputBindings.length >= MAX_OUTPUTS) throw new Error(t('tooManyOutputs'))
      const type = outputType(sourceId, slot)
      checkType(type)
      const index = state.outputBindings.length
      state.outputMap.set(key, index)
      state.outputBindings.push({ node: sourceId, slot, type })
      return index
    }
    for (const state of states) {
      for (const id of state.selected) {
        const inputs = state.inner[id].inputs || {}
        for (const [name, value] of Object.entries(inputs)) {
          if (!isLink(value, prompt)) continue
          const source = String(value[0])
          if (state.selected.has(source)) continue
          checkType(outputType(source, value[1]))
          checkType(nodeInputType(id, name))
          if (state.inputBindings.length >= MAX_INPUTS) throw new Error(t('tooManyInputs'))
          const key = 'in_' + state.inputBindings.length
          state.inputBindings.push({ key, node: id, input: name, type: nodeInputType(id, name) })
          const sourceState = stateByNode.get(source)
          if (sourceState) {
            const index = addOutput(sourceState, source, value[1])
            state.proxyInputs[key] = [sourceState.proxyId, index]
          } else {
            state.proxyInputs[key] = [value[0], value[1]]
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
        const sourceState = stateByNode.get(source)
        if (!sourceState) continue
        checkType(outputType(source, value[1]))
        checkType(nodeInputType(id, name))
        const index = addOutput(sourceState, source, value[1])
        node.inputs[name] = [sourceState.proxyId, index]
      }
    }
    for (const state of states) {
      if (!state.outputBindings.length) throw new Error(`${state.region.label || t('toolbarRegion')}: ${t('noRegionOutput')}`)
      for (const id of state.selected) delete copy[id]
      copy[state.proxyId] = {
        class_type: 'SchedulerSubgraphCompute',
        _meta: { title: 'Remote compute · ' + state.placement.label },
        inputs: {
          placement: state.placement.label,
          graph: JSON.stringify(state.inner),
          bindings: JSON.stringify({ inputs: state.inputBindings, outputs: state.outputBindings }),
          ...state.proxyInputs
        }
      }
    }
    return {
      prompt: copy,
      jobs: states.map((state) => ({
        region: state.region,
        placement: state.placement,
        inner: state.inner,
        typed: needsTypedTransport(state.outputBindings, state.inputBindings)
      }))
    }
  }

  async function preflight(inner, placement, typed) {
    const response = await fetch(base + 'compute/preflight', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ deployment: placement.deployment_id, graph: inner, typed: !!typed })
    })
    let body = {}
    try { body = await response.json() } catch (ignored) { body = {} }
    if (!response.ok) return { ok: false, code: body.code || response.status }
    return body
  }

  function showPreflightFailure(report, region) {
    const lines = []
    if (region) {
      lines.push({
        title: t('toolbarRegion'),
        items: [`${region.label || region.deployment_id || t('toolbarUnbound')} (${region.id})`]
      })
    }
    if (Array.isArray(report.missing_nodes) && report.missing_nodes.length) {
      lines.push({
        title: t('missingNodes'),
        items: report.missing_nodes.map((entry) => `${entry.class_type} · ${entry.title || ''} (#${entry.node})`)
      })
    }
    if (Array.isArray(report.missing_models) && report.missing_models.length) {
      lines.push({
        title: t('missingModels'),
        items: report.missing_models.map((entry) => `${entry.input}: ${entry.value} (#${entry.node})`)
      })
    }
    if (Array.isArray(report.missing_values) && report.missing_values.length) {
      lines.push({
        title: t('missingValues'),
        items: report.missing_values.map((entry) => `${entry.input}: ${entry.value} (#${entry.node})`)
      })
    }
    lines.push(t('unchanged'))
    dialog(t('missingTitle'), lines)
  }

  async function queueRemote(nodes, placement) {
    const currentApp = app()
    if (!currentApp?.queuePrompt) {
      failure(t('failedTitle'), t('preflightFailed'))
      return
    }
    try {
      assignSelection(nodes, placement)
      if (!await waitQueueWrapper()) {
        failure(t('failedTitle'), t('queueUnavailable'))
        return
      }
      await currentApp.queuePrompt(0, 1)
    } catch (error) {
      failure(t('failedTitle'), error?.message || String(error))
    }
  }

  function installQueueWrapper() {
    const api = window.comfyAPI?.api?.api
    if (!api || typeof api.queuePrompt !== 'function') return false
    hookGraphEvents()
    if (api.queuePrompt.__vosRemote) return true
    const original = api.queuePrompt
    const wrapped = async function (number, data, options) {
      loadRegions()
      if (!regions.length) return original.apply(this, arguments)
      await refreshPlacements()
      let rewritten
      try {
        rewritten = rewriteRegions(data.output)
      } catch (error) {
        failure(t('failedTitle'), error?.message || String(error))
        return { prompt_id: null }
      }
      for (const job of rewritten.jobs) {
        let report
        try {
          report = await preflight(job.inner, job.placement, job.typed)
        } catch (error) {
          failure(t('failedTitle'), t('preflightFailed') + (error?.message || String(error)))
          return { prompt_id: null }
        }
        if (!report.ok) {
          if (report.missing_nodes || report.missing_models || report.missing_values) {
            showPreflightFailure(report, job.region)
          } else {
            failure(t('failedTitle'), describePlacementError(report.code))
          }
          return { prompt_id: null }
        }
      }
      const payload = { ...data, output: rewritten.prompt }
      return original.call(this, number, payload, options)
    }
    wrapped.__vosRemote = true
    api.queuePrompt = wrapped
    return true
  }

  async function waitQueueWrapper() {
    for (let tries = 0; tries < 20; tries++) {
      if (installQueueWrapper()) return true
      await new Promise((resolve) => setTimeout(resolve, 100))
    }
    return installQueueWrapper()
  }

  function installQueueWrapperWithRetry() {
    if (installQueueWrapper()) return
    let tries = 0
    const poll = setInterval(() => {
      if (installQueueWrapper() || ++tries > 120) clearInterval(poll)
    }, 250)
  }

  function registerExtension() {
    const current = app()
    if (registered) return true
    if (!current?.registerExtension || !current?.extensionManager) return false
    try {
      current.registerExtension({
        name: 'Vos.RemoteSelection',
        commands: [
          {
            id: REMOTE_COMMAND_ID,
            icon: 'icon-[lucide--server]',
            label: t('menu'),
            tooltip: t('menu'),
            function: () => togglePopover('remote')
          },
          {
            id: RECOMMEND_COMMAND_ID,
            icon: 'icon-[lucide--sparkles]',
            label: t('recommendTitle'),
            tooltip: t('recommendTitle'),
            function: () => togglePopover('recommend')
          }
        ],
        afterConfigureGraph() {
          loadedGraph = null
          nativeRegionGroups.clear()
          nativeGroupFits.clear()
          recommendHoverKey = ''
          recommendVisible = false
          loadRegions(true)
          toolbarKey = ''
          recommendPanelKey = ''
          popoverMode = null
          scheduleOverlay()
        },
        getSelectionToolboxCommands() {
          return selectionContext(app()?.canvas).ids.length ? SELECTION_COMMANDS : []
        },
        getCanvasMenuItems(canvas) {
          const items = []
          const nodes = executableNodes(selectedNodes(canvas))
          if (nodes.length) {
            refreshPlacements()
            const options = placements.map((placement) => ({
              content: placement.label,
              callback: () => queueRemote(nodes, placement)
            }))
            if (!options.length) options.push({ content: t('noPlacements'), disabled: true })
            items.push({
              content: t('menu'),
              has_submenu: true,
              submenu: { options }
            })
            const context = selectionContext(canvas)
            const info = context.groupRegion
              ? { state: 'region', region: context.groupRegion } : findRegionForSelection(context.ids)
            if (info.state === 'new') {
              const data = graphData()
              if (!analyzeGroup(context.ids, data).valid) {
                const completion = completeGroup(context.ids, data)
                if (completion) {
                  items.push({
                    content: t('completeSelection'),
                    callback: () => selectNodeIds(completion.ids)
                  })
                }
              }
            }
          }
          if (recommendDirty) {
            recommendDirty = false
            computeRecommendations()
          }
          if (recommendations.length) {
            items.push({
              content: t('recommendTitle'),
              has_submenu: true,
              submenu: {
                options: recommendations.map((candidate, index) => ({
                  content: `${t('recommendCard')} ${index + 1} · ${candidate.ids.length} ${t('recommendNodes')} · ${candidate.summary}`,
                  callback: () => selectCandidate(candidate)
                }))
              }
            })
          }
          return items
        }
      })
      registered = true
      return true
    } catch (error) {
      console.error('VOS remote selection registration failed', error)
      return false
    }
  }

  window.vosRemoteSelection = {
    mount: mountSidebar,
    unmount: unmountSidebar
  }

  function start() {
    const current = app()
    if (!current?.registerExtension || !current?.extensionManager || !registerExtension()) {
      if (!timer) timer = setInterval(start, 250)
      return
    }
    clearInterval(timer)
    timer = undefined
    style()
    hookGraphEvents()
    hookPopoverDismiss()
    hookToolboxLabels()
    refreshPlacements()
    setInterval(refreshPlacements, 30000)
    installQueueWrapperWithRetry()
    hookCanvasWithRetry()
    loadRegions(true)
    scheduleOverlay()
  }

  start()
})()
