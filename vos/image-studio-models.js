// Image Studio model download dialog, opened from the Image Studio Generate node.
(() => {
  const base = '/app/com.ictrek.comfyui/'
  const endpoint = base + 'image-studio/models'
  const zh = /^zh(?:[-_]|$)/i.test(navigator.language)
  const words = {
    button: ['下载模型', 'Download model'],
    title: ['Image Studio 模型', 'Image Studio models'],
    close: ['关闭', 'Close'],
    refresh: ['刷新', 'Refresh'],
    loading: ['加载中…', 'Loading…'],
    empty: ['没有可用模型。', 'No models available.'],
    model: ['模型', 'Model'],
    status: ['状态', 'Status'],
    size: ['大小', 'Size'],
    action: ['操作', 'Action'],
    ready: ['已就绪', 'Ready'],
    downloading: ['下载中', 'Downloading'],
    missing: ['未下载', 'Not downloaded'],
    failed: ['失败', 'Failed'],
    unknown: ['未知', 'Unknown'],
    cloud: ['云端可用', 'Cloud ready'],
    download: ['下载', 'Download'],
    retry: ['重试', 'Retry'],
    downloadingButton: ['下载中…', 'Downloading…'],
    submitted: ['已提交到 V-Scheduler，正在等待状态更新。', 'Submitted to V-Scheduler. Waiting for status.'],
    updated: ['模型已就绪，已刷新模型列表。', 'Model is ready and the model list has been refreshed.'],
    signIn: ['需要 VOS 登录。', 'VOS sign-in is required.'],
    failedAction: ['操作失败：', 'Failed: ']
  }
  const t = key => words[key][zh ? 0 : 1]

  const style = document.createElement('style')
  style.textContent = `
    .vos-is-dialog { padding: 0; width: min(860px, 94vw); max-height: 86vh; overflow: auto; border-radius: 12px;
      color: var(--fg-color, #e5e5e5); background: var(--comfy-menu-bg, #22242b); border: 1px solid var(--border-color, #484e5b); }
    .vos-is-dialog::backdrop { background: #0007; }
    .vos-is-dialog > header { position: sticky; top: 0; z-index: 1; display: flex; align-items: center;
      justify-content: space-between; gap: 1rem; padding: 12px 16px; background: inherit;
      border-bottom: 1px solid var(--border-color, #484e5b); }
    .vos-is-dialog > header h2 { margin: 0; font-size: 15px; font-weight: 600; }
    .vos-is-dialog > header button { padding: .1rem .35rem; font-size: 15px; cursor: pointer; color: inherit;
      background: transparent; border: 0; }
    .vos-is-body { display: flex; flex-direction: column; gap: .7rem; padding: 12px 16px 16px; font-size: 13px; }
    .vos-is-toolbar { display: flex; align-items: center; justify-content: space-between; gap: .6rem; }
    .vos-is-toolbar button, .vos-is-body td button { padding: .25rem .6rem; font: inherit; color: inherit; cursor: pointer;
      border-radius: 6px; border: 1px solid var(--border-color, #484e5b); background: var(--comfy-input-bg, #2c3038); }
    .vos-is-toolbar button:hover, .vos-is-body td button:hover { background: color-mix(in srgb, currentColor 14%, transparent); }
    .vos-is-body td button:disabled { cursor: default; opacity: .6; }
    .vos-is-body table { width: 100%; border-collapse: collapse; }
    .vos-is-body th { padding: .3rem .4rem; font-size: 12px; font-weight: 600; text-align: left; opacity: .8;
      white-space: nowrap; border-bottom: 1px solid var(--border-color, #484e5b); }
    .vos-is-body td { padding: .35rem .4rem; vertical-align: middle; overflow-wrap: anywhere;
      border-bottom: 1px solid color-mix(in srgb, currentColor 12%, transparent); }
    .vos-is-body .vos-is-name { display: flex; flex-direction: column; gap: .15rem; }
    .vos-is-body .vos-is-name code { font-size: 11px; opacity: .7; }
    .vos-is-body .vos-is-desc { font-size: 11px; opacity: .7; }
    .vos-is-body .vos-is-empty { padding: .8rem .4rem; opacity: .7; }
    .vos-is-body .vos-is-error { color: #e05c5c; }
    .vos-is-body .vos-is-ok { color: #4caf50; }
  `
  document.head.append(style)

  async function call(method, path, body) {
    const response = await fetch(endpoint + path, {
      method,
      headers: body ? { 'Content-Type': 'application/json' } : undefined,
      body: body ? JSON.stringify(body) : undefined
    })
    if (response.status === 401) throw new Error(t('signIn'))
    const text = await response.text()
    let result = {}
    try { result = text ? JSON.parse(text) : {} } catch (ignored) { result = {} }
    if (!response.ok) {
      throw new Error(result.reason || result.code || result.detail || `${response.status}`)
    }
    return result
  }

  function sizeText(bytes) {
    if (typeof bytes !== 'number' || !(bytes > 0)) return ''
    const units = ['B', 'KB', 'MB', 'GB']
    let value = bytes
    let index = 0
    while (value >= 1024 && index < units.length - 1) {
      value /= 1024
      index++
    }
    return `${value.toFixed(index === 0 ? 0 : 2)} ${units[index]}`
  }

  function entries(models) {
    const result = []
    for (const model of models) {
      for (const variant of model.variants || []) {
        result.push({
          key: model.key,
          variant: variant.id || '',
          label: `${model.name} · ${variant.name}`,
          description: variant.description || model.description || '',
          item: variant
        })
      }
      result.push({
        key: model.key,
        variant: '',
        label: model.name,
        description: model.description || '',
        item: model
      })
    }
    return result
  }

  const entryKey = entry => `${entry.key}::${entry.variant}`
  const optionValue = entry => entry.variant ? `${entry.key}@${entry.variant}` : entry.key
  const isDownloading = item => item.status === 'downloading'
  const isImageModel = entry => {
    const capabilities = entry.item.capabilities || []
    return capabilities.includes('txt2img') || capabilities.includes('img2img')
  }

  function statusText(item) {
    if (item.source === 'v-router') return t('cloud')
    if (item.status === 'ready') return t('ready')
    if (item.status === 'downloading') {
      const progress = typeof item.progress === 'number' ? ` ${Math.round(item.progress * 100)}%` : ''
      return t('downloading') + progress
    }
    if (item.status === 'failed') return item.error ? `${t('failed')}: ${item.error}` : t('failed')
    if (item.status === 'missing') return t('missing')
    return item.status || t('unknown')
  }

  let dialog
  let statusLine
  let messageLine
  let tbody
  let rows = []
  let busy = ''
  let pollTimer
  let pollUntil = 0
  let firstLoad = true
  let readyKeys = new Set()
  let modelsCache = []
  let modelsRequest

  function imageStudioNodes() {
    const app = window.comfyAPI?.app?.app
    return (app?.graph?._nodes || []).filter(node =>
      node?.constructor?.comfyClass === 'ImageStudioGenerate' || node?.type === 'ImageStudioGenerate')
  }

  function applyModelOptions(node, models) {
    const widget = node?.widgets?.find(item => item.name === 'model_key')
    if (!widget) return
    const list = entries(models || []).filter(isImageModel)
    if (!list.length) return
    const ready = list.filter(entry => entry.item.status === 'ready')
    const missing = list.filter(entry => entry.item.status !== 'ready')
    const ordered = ready.concat(missing)
    const labels = new Map(ordered.map(entry => [optionValue(entry), entry.label]))
    const disabled = new Set(missing.map(optionValue))
    widget.options = {
      ...widget.options,
      values: ordered.map(optionValue),
      getOptionLabel: value => labels.get(value) || value,
      disabledValues: disabled
    }
  }

  function applyModelsToNodes(models) {
    for (const node of imageStudioNodes()) applyModelOptions(node, models)
  }

  async function fetchModels() {
    const models = await call('GET', '')
    modelsCache = Array.isArray(models) ? models : []
    applyModelsToNodes(modelsCache)
    return modelsCache
  }

  function refreshModels() {
    if (!modelsRequest) {
      modelsRequest = fetchModels().finally(() => { modelsRequest = undefined })
    }
    return modelsRequest
  }

  function draw() {
    tbody.replaceChildren()
    const list = entries(rows)
    if (!list.length) {
      const line = document.createElement('tr')
      const cell = document.createElement('td')
      cell.colSpan = 4
      cell.className = 'vos-is-empty'
      cell.textContent = t('empty')
      line.append(cell)
      tbody.append(line)
      return
    }
    for (const entry of list) {
      const line = document.createElement('tr')
      const nameCell = document.createElement('td')
      const nameBox = document.createElement('div')
      nameBox.className = 'vos-is-name'
      const name = document.createElement('span')
      name.textContent = entry.label
      nameBox.append(name)
      const code = document.createElement('code')
      code.textContent = optionValue(entry)
      nameBox.append(code)
      if (entry.description) {
        const description = document.createElement('span')
        description.className = 'vos-is-desc'
        description.textContent = entry.description
        nameBox.append(description)
      }
      nameCell.append(nameBox)
      line.append(nameCell)

      const statusCell = document.createElement('td')
      statusCell.textContent = statusText(entry.item)
      line.append(statusCell)

      const sizeCell = document.createElement('td')
      sizeCell.textContent = sizeText(entry.item.size || entry.item.total_bytes)
      line.append(sizeCell)

      const actionCell = document.createElement('td')
      if (entry.item.source !== 'v-router' && entry.item.status !== 'ready') {
        const button = document.createElement('button')
        button.type = 'button'
        button.disabled = Boolean(busy) || isDownloading(entry.item)
        button.textContent = busy === entryKey(entry)
          ? t('downloadingButton')
          : isDownloading(entry.item)
            ? t('downloadingButton')
            : entry.item.status === 'failed' ? t('retry') : t('download')
        button.onclick = () => pull(entry)
        actionCell.append(button)
      }
      line.append(actionCell)
      tbody.append(line)
    }
  }

  function schedule() {
    clearTimeout(pollTimer)
    if (!dialog?.open) return
    const downloading = rows.some(model => [model, ...(model.variants || [])].some(isDownloading))
    if (!downloading && Date.now() > pollUntil) return
    pollTimer = setTimeout(load, 3000)
  }

  async function load(preserveMessage = false) {
    statusLine.textContent = t('loading')
    if (!preserveMessage) {
      messageLine.textContent = ''
      messageLine.className = ''
    }
    try {
      const models = await fetchModels()
      rows = models
      const ready = new Set(entries(rows)
        .filter(entry => entry.item.status === 'ready' && entry.item.source !== 'v-router')
        .map(entryKey))
      if (!firstLoad && [...ready].some(key => !readyKeys.has(key))) {
        const app = window.comfyAPI?.app?.app
        if (typeof app?.refreshComboInNodes === 'function') {
          await app.refreshComboInNodes().catch(() => undefined)
          applyModelsToNodes(modelsCache)
        }
        messageLine.textContent = t('updated')
        messageLine.className = 'vos-is-ok'
      }
      readyKeys = ready
      firstLoad = false
      statusLine.textContent = ''
    } catch (error) {
      statusLine.textContent = ''
      messageLine.textContent = error.message
      messageLine.className = 'vos-is-error'
    }
    draw()
    schedule()
  }

  async function pull(entry) {
    busy = entryKey(entry)
    messageLine.textContent = ''
    messageLine.className = ''
    draw()
    try {
      const query = entry.variant ? `?variant=${encodeURIComponent(entry.variant)}` : ''
      await call('POST', `/${encodeURIComponent(entry.key)}/pull${query}`)
      pollUntil = Date.now() + 15000
      messageLine.textContent = t('submitted')
    } catch (error) {
      messageLine.textContent = t('failedAction') + error.message
      messageLine.className = 'vos-is-error'
    } finally {
      busy = ''
      await load(true)
    }
  }

  function buildDialog() {
    dialog = document.createElement('dialog')
    dialog.className = 'vos-is-dialog'
    dialog.setAttribute('aria-label', t('title'))
    const header = document.createElement('header')
    const title = document.createElement('h2')
    title.textContent = t('title')
    const close = document.createElement('button')
    close.type = 'button'
    close.textContent = '✕'
    close.setAttribute('aria-label', t('close'))
    close.onclick = () => dialog.close()
    header.append(title, close)

    const body = document.createElement('div')
    body.className = 'vos-is-body'
    const toolbar = document.createElement('div')
    toolbar.className = 'vos-is-toolbar'
    statusLine = document.createElement('span')
    const refresh = document.createElement('button')
    refresh.type = 'button'
    refresh.textContent = t('refresh')
    refresh.onclick = () => load(false)
    toolbar.append(statusLine, refresh)
    messageLine = document.createElement('p')
    messageLine.className = 'vos-is-error'

    const table = document.createElement('table')
    const thead = document.createElement('thead')
    const headRow = document.createElement('tr')
    for (const label of [t('model'), t('status'), t('size'), t('action')]) {
      const th = document.createElement('th')
      th.textContent = label
      headRow.append(th)
    }
    thead.append(headRow)
    tbody = document.createElement('tbody')
    table.append(thead, tbody)
    body.append(toolbar, messageLine, table)
    dialog.append(header, body)
    dialog.addEventListener('click', event => {
      if (event.target === dialog) dialog.close()
    })
    dialog.addEventListener('close', () => clearTimeout(pollTimer))
    document.body.append(dialog)
  }

  function openDialog() {
    if (!dialog) buildDialog()
    if (!dialog.open) dialog.showModal()
    load(false)
  }

  function addButton(node) {
    if (node?.constructor?.comfyClass !== 'ImageStudioGenerate' && node?.type !== 'ImageStudioGenerate') return
    if (node.widgets?.some(widget => widget.name === t('button'))) return
    const widget = node.addWidget('button', t('button'), '', () => openDialog(), { serialize: false })
    widget.serialize = false
    node.widgets.pop()
    const index = node.widgets.findIndex(item => item.name === 'model_key')
    if (index >= 0) node.widgets.splice(index + 1, 0, widget)
    else node.widgets.push(widget)
    if (modelsCache.length) applyModelOptions(node, modelsCache)
    refreshModels().catch(() => undefined)
  }

  async function start() {
    for (let i = 0; i < 200; i++) {
      const app = window.comfyAPI?.app?.app
      if (app?.registerExtension && app?.extensionManager) {
        try {
          app.registerExtension({
            name: 'Vos.ImageStudioModels',
            nodeCreated: addButton
          })
        } catch (error) {
          console.error('VOS Image Studio model dialog registration failed', error)
          return
        }
        for (const node of app.graph?._nodes || []) addButton(node)
        return
      }
      await new Promise(resolve => setTimeout(resolve, 50))
    }
    console.warn('Image Studio model dialog is unavailable')
  }

  start()
})()
