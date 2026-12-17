// Run canvas-selected nodes on a V-Scheduler compute node for one queue submission.
(() => {
  const base = '/app/com.ictrek.comfyui/'
  const MAX_OUTPUTS = 8
  const FORBIDDEN_TYPES = new Set([
    'MODEL', 'CLIP', 'VAE', 'CONDITIONING', 'CONTROL_NET', 'GUIDER', 'SAMPLER', 'SIGMAS',
    'NOISE', 'MODEL_PATCH', 'CLIP_VISION', 'CLIP_VISION_OUTPUT', 'STYLE_MODEL', 'GLIGEN',
    'UPSCALE_MODEL', 'AUDIO_ENCODER', 'AUDIO_ENCODER_OUTPUT'
  ])
  const zh = /^zh(?:[-_]|$)/i.test(navigator.language)
  const words = {
    menu: ['在计算节点执行', 'Run on compute node'],
    noPlacements: ['没有运行中的计算节点', 'No running compute node'],
    loading: ['正在加载计算节点…', 'Loading compute nodes…'],
    failedTitle: ['远程计算失败', 'Remote compute failed'],
    missingTitle: ['远程计算缺少依赖', 'Remote compute is missing dependencies'],
    missingNodes: ['缺少自定义节点', 'Missing custom nodes'],
    missingModels: ['缺少模型', 'Missing models'],
    missingValues: ['缺少选项', 'Missing options'],
    unchanged: ['原画布未改动。', 'The canvas was not changed.'],
    emptySelection: ['选区内没有可执行的节点。', 'The selection has no executable nodes.'],
    disconnected: ['选区包含多个互不相连的节点组，请分别执行。', 'The selection has more than one disconnected group; run them separately.'],
    tooManyOutputs: ['选区输出超过 8 个，请缩小范围。', 'The selection has more than 8 outputs; select fewer nodes.'],
    unsupportedType: ['不支持跨计算节点的数据类型：', 'Unsupported boundary data type: '],
    preflightFailed: ['无法检查计算节点：', 'Cannot check the compute node: '],
    queueUnavailable: ['队列接口未就绪。', 'Queue API is not ready.'],
    unreachable: ['无法连接计算节点。', 'Cannot reach the compute node.'],
    noCredentials: ['V-Scheduler 尚未配置。', 'V-Scheduler is not configured.'],
    unknownPlacement: ['计算节点部署已不可用。', 'The compute node deployment is gone.'],
    uploadFailed: ['输入上传失败：', 'Input upload failed: '],
    close: ['关闭', 'Close']
  }
  const t = (key) => words[key][zh ? 0 : 1]
  const app = () => window.comfyAPI?.app?.app
  let placements = []
  let pending = null
  let timer
  let registered = false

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
        if (Array.isArray(rows)) placements = rows
      }
    } catch (ignored) {
      // Keep the last list; the menu shows no deployments until a refresh works.
    }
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

  function checkType(type) {
    if (!type || type === '*') return
    const parts = String(type).split(',').map((part) => part.trim()).filter(Boolean)
    if (parts.some((part) => FORBIDDEN_TYPES.has(part))) throw new Error(t('unsupportedType') + type)
  }

  function rewritePrompt(prompt, nodes, placement) {
    if (!prompt || typeof prompt !== 'object') throw new Error(t('emptySelection'))
    const selected = new Set()
    for (const node of nodes) {
      if (node.output) continue
      if (Object.prototype.hasOwnProperty.call(prompt, node.id)) selected.add(node.id)
    }
    if (!selected.size) throw new Error(t('emptySelection'))

    const inner = {}
    for (const id of selected) inner[id] = JSON.parse(JSON.stringify(prompt[id]))

    const neighbors = new Map([...selected].map((id) => [id, new Set()]))
    for (const id of selected) {
      for (const value of Object.values(inner[id].inputs || {})) {
        if (!isLink(value, prompt)) continue
        const source = value[0]
        if (!selected.has(source)) continue
        neighbors.get(id).add(source)
        neighbors.get(source).add(id)
      }
    }
    const pendingNodes = [...selected]
    let components = 0
    const seen = new Set()
    while (pendingNodes.length) {
      const start = pendingNodes.pop()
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
    if (components > 1) throw new Error(t('disconnected'))

    const inputBindings = []
    const proxyInputs = {}
    let inputIndex = 0
    for (const id of selected) {
      const inputs = inner[id].inputs || {}
      for (const [name, value] of Object.entries(inputs)) {
        if (!isLink(value, prompt)) continue
        const source = String(value[0])
        if (selected.has(source)) continue
        checkType(outputType(source, value[1]))
        checkType(nodeInputType(id, name))
        const key = 'in_' + inputIndex++
        if (inputIndex > 64) throw new Error(t('tooManyOutputs'))
        inputBindings.push({ key, node: id, input: name, type: nodeInputType(id, name) })
        proxyInputs[key] = [value[0], value[1]]
      }
    }

    const copy = JSON.parse(JSON.stringify(prompt))
    const outputMap = new Map()
    const outputBindings = []
    let proxyId = 1
    for (const key of Object.keys(prompt)) {
      const number = Number(key)
      if (Number.isInteger(number) && number >= proxyId) proxyId = number + 1
    }
    proxyId = String(proxyId)
    for (const [id, node] of Object.entries(copy)) {
      if (selected.has(id)) continue
      const inputs = node.inputs || {}
      for (const [name, value] of Object.entries(inputs)) {
        if (!isLink(value, prompt)) continue
        const source = String(value[0])
        if (!selected.has(source)) continue
        const slot = value[1]
        const key = source + ':' + slot
        let index = outputMap.get(key)
        if (index === undefined) {
          index = outputBindings.length
          if (index >= MAX_OUTPUTS) throw new Error(t('tooManyOutputs'))
          outputMap.set(key, index)
          outputBindings.push({ node: source, slot, type: outputType(source, slot) })
        }
        checkType(outputType(source, slot))
        checkType(nodeInputType(id, name))
        node.inputs[name] = [proxyId, index]
      }
    }
    for (const id of selected) delete copy[id]
    copy[proxyId] = {
      class_type: 'SchedulerSubgraphCompute',
      _meta: { title: 'Remote compute · ' + placement.label },
      inputs: {
        placement: placement.label,
        graph: JSON.stringify(inner),
        bindings: JSON.stringify({ inputs: inputBindings, outputs: outputBindings }),
        ...proxyInputs
      }
    }
    const scalarTypes = new Set(['INT', 'FLOAT', 'STRING', 'BOOLEAN', 'COMBO'])
    const typed = outputBindings.length !== 1
      || String(outputBindings[0].type || '').toUpperCase() !== 'IMAGE'
      || inputBindings.some((binding) => {
        const type = String(binding.type || '').toUpperCase()
        return !!type && type !== 'IMAGE' && !scalarTypes.has(type)
      })
    return { prompt: copy, inner, typed }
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

  function showPreflightFailure(report) {
    const lines = []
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
    if (!currentApp?.graphToPrompt || !currentApp?.queuePrompt) {
      failure(t('failedTitle'), t('preflightFailed'))
      return
    }
    try {
      const snapshot = await currentApp.graphToPrompt()
      const rewritten = rewritePrompt(snapshot.output, nodes, placement)
      const report = await preflight(rewritten.inner, placement, rewritten.typed)
      if (!report.ok) {
        if (report.missing_nodes || report.missing_models || report.missing_values) showPreflightFailure(report)
        else failure(t('failedTitle'), describePlacementError(report.code))
        return
      }
      if (!await waitQueueWrapper()) {
        failure(t('failedTitle'), t('queueUnavailable'))
        return
      }
      pending = { nodes, placement }
      try {
        await currentApp.queuePrompt(0, 1)
      } finally {
        pending = null
      }
    } catch (error) {
      failure(t('failedTitle'), error?.message || String(error))
    }
  }

  function installQueueWrapper() {
    const api = window.comfyAPI?.api?.api
    if (!api || typeof api.queuePrompt !== 'function') return false
    if (api.queuePrompt.__vosRemote) return true
    const original = api.queuePrompt
    const wrapped = async function (number, data, options) {
      const current = pending
      if (!current) return original.apply(this, arguments)
      pending = null
      let rewritten
      try {
        rewritten = rewritePrompt(data.output, current.nodes, current.placement)
      } catch (error) {
        failure(t('failedTitle'), error?.message || String(error))
        return { prompt_id: null }
      }
      const payload = { ...data, output: rewritten.prompt }
      return original.call(this, number, payload, options)
    }
    wrapped.__vosRemote = true
    api.queuePrompt = wrapped
    return true
  }

  function registerExtension() {
    const current = app()
    if (registered) return true
    if (!current?.registerExtension || !current?.extensionManager) return false
    try {
      current.registerExtension({
        name: 'Vos.RemoteSelection',
        getCanvasMenuItems(canvas) {
          const nodes = selectedNodes(canvas)
          if (!nodes.length) return []
          refreshPlacements()
          const options = placements.map((placement) => ({
            content: placement.label,
            callback: () => queueRemote(nodes, placement)
          }))
          if (!options.length) options.push({ content: t('noPlacements'), disabled: true })
          return [{
            content: t('menu'),
            has_submenu: true,
            submenu: { options }
          }]
        }
      })
      registered = true
      return true
    } catch (error) {
      console.error('VOS remote selection registration failed', error)
      return false
    }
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

  function start() {
    const current = app()
    if (!current?.registerExtension || !current?.extensionManager || !registerExtension()) {
      if (!timer) timer = setInterval(start, 250)
      return
    }
    clearInterval(timer)
    timer = undefined
    style()
    refreshPlacements()
    setInterval(refreshPlacements, 30000)
    installQueueWrapperWithRetry()
  }

  start()
})()
