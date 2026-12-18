// Bind canvas selections to V-Scheduler compute nodes for one queue submission.
(() => {
  const base = '/app/com.ictrek.comfyui/'
  const MAX_OUTPUTS = 8
  const MAX_INPUTS = 64
  const REGION_COLORS = ['#4A90E2', '#38A169', '#D69E2E', '#805AD5', '#E53E3E', '#319795']
  const FORBIDDEN_TYPES = new Set([
    'MODEL', 'CLIP', 'VAE', 'CONDITIONING', 'CONTROL_NET', 'GUIDER', 'SAMPLER', 'SIGMAS',
    'NOISE', 'MODEL_PATCH', 'CLIP_VISION', 'CLIP_VISION_OUTPUT', 'STYLE_MODEL', 'GLIGEN',
    'UPSCALE_MODEL', 'AUDIO_ENCODER', 'AUDIO_ENCODER_OUTPUT'
  ])
  const SCALAR_TYPES = new Set(['INT', 'FLOAT', 'STRING', 'BOOLEAN', 'COMBO'])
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
  let regionLayer = null
  let overlayFrame = 0
  const regionElements = new Map()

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
      .vos-remote-toolbar { position: fixed; top: 12px; left: 50%; transform: translateX(-50%);
        z-index: 1500; display: none; align-items: center; gap: 10px; padding: 8px 12px;
        border-radius: 10px; color: var(--fg-color, #e5e5e5); background: var(--comfy-menu-bg, #22242b);
        border: 1px solid var(--border-color, #484e5b); box-shadow: 0 4px 16px #0006;
        font-size: 13px; white-space: nowrap; }
      .vos-remote-toolbar.visible { display: flex; }
      .vos-remote-toolbar label { display: flex; align-items: center; gap: 6px; }
      .vos-remote-toolbar select { padding: 4px 8px; border-radius: 6px; color: inherit;
        background: var(--comfy-input-bg, #2c2f38); border: 1px solid var(--border-color, #484e5b); }
      .vos-remote-toolbar button { padding: 4px 8px; border-radius: 6px; cursor: pointer;
        color: inherit; background: transparent; border: 1px solid var(--border-color, #484e5b); }
      .vos-remote-toolbar button:disabled { opacity: .45; cursor: default; }
      .vos-remote-toolbar .vos-remote-hint { opacity: .7; }
      .vos-remote-layer { position: fixed; inset: 0; pointer-events: none; z-index: 1400; }
      .vos-remote-region { position: fixed; box-sizing: border-box; border: 2px solid;
        border-radius: 8px; pointer-events: none; }
      .vos-remote-region-badge { position: absolute; left: -2px; top: 0; transform: translateY(-100%);
        pointer-events: auto; max-width: 100%; padding: 2px 8px; border: 0; border-radius: 6px 6px 0 0;
        color: #fff; font-size: 11px; line-height: 18px; cursor: pointer; overflow: hidden;
        text-overflow: ellipsis; white-space: nowrap; }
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

  function checkType(type) {
    if (!type || type === '*') return
    const parts = String(type).split(',').map((part) => part.trim()).filter(Boolean)
    if (parts.some((part) => FORBIDDEN_TYPES.has(part))) throw new Error(t('unsupportedType') + type)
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

  function loadRegions(force = false) {
    const currentGraph = graph()
    if (!currentGraph || (!force && currentGraph === loadedGraph)) return
    loadedGraph = currentGraph
    regions = normalizeRegions(currentGraph.extra?.vosRemoteRegions)
    toolbarKey = ''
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

  function selectRegion(regionId) {
    const region = regions.find((entry) => entry.id === regionId)
    if (!region) return
    const nodes = region.nodes.map(graphNode).filter(Boolean)
    if (!nodes.length) return
    const canvas = app()?.canvas
    if (canvas?.selectItems) canvas.selectItems(nodes)
    else if (canvas) canvas.selectedItems = new Set(nodes)
    toolbarKey = ''
    scheduleOverlay()
  }

  function ensureToolbar() {
    if (toolbar) return toolbar
    toolbar = document.createElement('div')
    toolbar.className = 'vos-remote-toolbar'
    const count = document.createElement('span')
    const label = document.createElement('label')
    const labelText = document.createElement('span')
    labelText.textContent = t('toolbarRunOn')
    const select = document.createElement('select')
    select.setAttribute('aria-label', t('toolbarRunOn'))
    const hint = document.createElement('span')
    hint.className = 'vos-remote-hint'
    const clear = document.createElement('button')
    clear.type = 'button'
    clear.textContent = t('toolbarClear')
    label.append(labelText, select)
    toolbar.append(count, label, hint, clear)
    toolbar.vosCount = count
    toolbar.vosSelect = select
    toolbar.vosHint = hint
    toolbar.vosClear = clear
    for (const type of ['pointerdown', 'mousedown', 'click']) {
      toolbar.addEventListener(type, (event) => event.stopPropagation())
    }
    select.addEventListener('change', () => {
      const canvas = app()?.canvas
      const ids = executableNodes(selectedNodes(canvas)).map((node) => node.id)
      const info = findRegionForSelection(ids)
      if (info.state === 'mixed' || info.state === 'none') return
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
    clear.addEventListener('click', () => {
      const canvas = app()?.canvas
      const ids = executableNodes(selectedNodes(canvas)).map((node) => node.id)
      const info = findRegionForSelection(ids)
      if (info.state !== 'region') return
      removeRegion(info.region.id)
      persistRegions()
      toolbarKey = ''
      updateOverlay()
    })
    document.body.append(toolbar)
    return toolbar
  }

  function renderToolbar() {
    const canvas = app()?.canvas
    const nodes = executableNodes(selectedNodes(canvas))
    if (!nodes.length) {
      if (toolbar) toolbar.classList.remove('visible')
      toolbarKey = ''
      return
    }
    ensureToolbar()
    const ids = nodes.map((node) => node.id)
    const info = findRegionForSelection(ids)
    const key = ids.join(',') + '|' + info.state + '|' + (info.region?.id || '') + '|'
      + (info.region?.deployment_id || '') + '|' + (info.region?.label || '') + '|'
      + placements.map((placement) => placement.deployment_id + ':' + placement.label).join(',')
    if (key === toolbarKey) return
    toolbarKey = key
    toolbar.classList.add('visible')
    toolbar.vosCount.textContent = zh ? `已选 ${nodes.length} 个节点` : `${nodes.length} nodes selected`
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
    if (info.state === 'mixed') {
      toolbar.vosSelect.disabled = true
      toolbar.vosSelect.value = ''
      toolbar.vosHint.textContent = t('mixedRegion')
      toolbar.vosClear.disabled = true
    } else {
      toolbar.vosSelect.disabled = false
      toolbar.vosSelect.value = info.region?.deployment_id || ''
      toolbar.vosHint.textContent = info.state === 'new' ? t('toolbarUnbound') : ''
      toolbar.vosClear.disabled = info.state !== 'region'
    }
  }

  function ensureRegionLayer() {
    if (!regionLayer) {
      regionLayer = document.createElement('div')
      regionLayer.className = 'vos-remote-layer'
      document.body.append(regionLayer)
    }
    return regionLayer
  }

  function renderRegionBoxes() {
    const canvas = app()?.canvas
    const currentGraph = graph()
    if (!canvas?.canvas || !currentGraph) return
    const rect = canvas.canvas.getBoundingClientRect()
    const scale = canvas.ds?.scale || 1
    const offset = canvas.ds?.offset || [0, 0]
    const layer = ensureRegionLayer()
    const seen = new Set()
    for (const region of regions) {
      const nodes = region.nodes.map(graphNode).filter(Boolean)
      if (!nodes.length) continue
      let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity
      for (const node of nodes) {
        const bounds = node.getBounding?.() || [node.pos?.[0] ?? node.x ?? 0, node.pos?.[1] ?? node.y ?? 0,
          node.size?.[0] ?? node.width ?? 0, node.size?.[1] ?? node.height ?? 0]
        minX = Math.min(minX, bounds[0])
        minY = Math.min(minY, bounds[1])
        maxX = Math.max(maxX, bounds[0] + bounds[2])
        maxY = Math.max(maxY, bounds[1] + bounds[3])
      }
      if (!Number.isFinite(minX) || !Number.isFinite(minY) || maxX <= minX || maxY <= minY) continue
      const pad = 20
      const left = rect.left + (minX - pad + offset[0]) * scale
      const top = rect.top + (minY - pad + offset[1]) * scale
      const width = (maxX - minX + pad * 2) * scale
      const height = (maxY - minY + pad * 2) * scale
      let element = regionElements.get(region.id)
      if (!element) {
        element = document.createElement('div')
        element.className = 'vos-remote-region'
        const badge = document.createElement('button')
        badge.type = 'button'
        badge.className = 'vos-remote-region-badge'
        badge.addEventListener('click', (event) => {
          event.preventDefault()
          event.stopPropagation()
          selectRegion(region.id)
        })
        element.append(badge)
        layer.append(element)
        regionElements.set(region.id, element)
      }
      seen.add(region.id)
      element.style.borderColor = region.color
      element.style.left = `${left}px`
      element.style.top = `${top}px`
      element.style.width = `${width}px`
      element.style.height = `${height}px`
      const badge = element.firstChild
      if (badge) {
        const placement = placements.find((entry) => entry.deployment_id === region.deployment_id)
        const label = placement?.label || region.label || t('toolbarUnbound')
        badge.textContent = `${t('toolbarRegion')} · ${label}`
        badge.title = label
        badge.style.background = region.color
      }
    }
    for (const [id, element] of regionElements) {
      if (!seen.has(id)) {
        element.remove()
        regionElements.delete(id)
      }
    }
  }

  function updateOverlay() {
    loadRegions()
    renderToolbar()
    renderRegionBoxes()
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
      toolbarKey = ''
      scheduleOverlay()
      return result
    }
    const previousRender = canvas.onRender
    canvas.onRender = function (...args) {
      const result = previousRender?.apply(this, args)
      scheduleOverlay()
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
        afterConfigureGraph() {
          loadedGraph = null
          loadRegions(true)
          toolbarKey = ''
          scheduleOverlay()
        },
        getCanvasMenuItems(canvas) {
          const nodes = executableNodes(selectedNodes(canvas))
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
    hookCanvasWithRetry()
    loadRegions(true)
    scheduleOverlay()
  }

  start()
})()
