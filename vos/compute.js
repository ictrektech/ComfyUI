// Compute node management for the ComfyUI sidebar, opened as a dialog.
(() => {
  const base = '/app/com.ictrek.comfyui/'
  const zh = /^zh(?:[-_]|$)/i.test(navigator.language)
  const words = {
    title: ['计算节点', 'Compute nodes'],
    manage: ['节点管理', 'Node management'],
    close: ['关闭', 'Close'],
    loading: ['加载中…', 'Loading…'],
    saving: ['正在保存…', 'Saving…'],
    testing: ['正在测试…', 'Testing…'],
    ready: ['就绪', 'Ready'],
    signIn: ['需要 VOS 登录。', 'VOS sign-in is required.'],
    admin: ['需要 VOS 管理员。', 'VOS administrator required.'],
    emptyNodes: ['没有可用节点。检查 V-Scheduler 的节点登记和镜像发布。', 'No nodes. Check node registration and published images in V-Scheduler.'],
    emptyDeployments: ['还没有部署。', 'Nothing deployed yet.'],
    credential: ['调度器连接', 'Scheduler connection'],
    configured: ['已配置', 'Configured'],
    missing: ['未配置', 'Not configured'],
    url: ['调度器地址', 'Scheduler URL'],
    token: ['服务令牌', 'Service token'],
    save: ['保存', 'Save'],
    test: ['测试', 'Test'],
    saved: ['已保存', 'Saved'],
    connected: ['连接正常，可用节点 %d 个', 'Connected, %d nodes available'],
    replaceHint: ['已保存，留空保持不变', 'Saved. Enter a new value to replace it.'],
    source: ['来源', 'Source'],
    savedAt: ['保存时间', 'Saved at'],
    worker: ['节点', 'Workers'],
    deployments: ['部署', 'Deployments'],
    node: ['节点', 'Node'],
    profile: ['配置', 'Profile'],
    image: ['镜像', 'Image'],
    endpoint: ['地址', 'Address'],
    start: ['启动', 'Start'],
    stop: ['停止', 'Stop'],
    state: ['状态', 'State'],
    model: ['模型', 'Model'],
    chooseModel: ['选择模型…', 'Choose a model…'],
    noModels: ['Model Hub 没有已就绪的模型', 'No ready model in Model Hub'],
    modelHubUnreachable: ['无法读取 Model Hub 的模型列表。', 'Cannot read the Model Hub model list.'],
    deploy: ['部署', 'Deploy'],
    remove: ['删除', 'Remove'],
    register: ['登记', 'Register'],
    downloadOnNode: ['在此节点下载', 'Download on this node'],
    nfsAutomatic: ['主节点完成校验后自动登记', 'Registers after primary verification'],
    weightsSwitch: ['正在切换权重来源', 'Switching weight source'],
    refresh: ['刷新', 'Refresh'],
    failed: ['操作失败：', 'Failed: '],
    rejected: ['令牌被 V-Scheduler 拒绝。请确认服务凭据属于 com.ictrek.comfyui。', 'V-Scheduler rejected the token. Check that the credential belongs to com.ictrek.comfyui.'],
    unreachable: ['无法连接 V-Scheduler。检查地址与容器网络。', 'Cannot reach V-Scheduler. Check the URL and container network.'],
    invalidResponse: ['V-Scheduler 返回了无法解析的响应。', 'V-Scheduler returned an unreadable response.'],
    noNodes: ['V-Scheduler 里没有已登记的算力节点。', 'V-Scheduler has no registered compute node.'],
    noPublishedImages: ['已安装的应用包没有声明镜像清单。重新打包并安装 ComfyUI 后才会出现可用节点。', 'The installed package declares no image list. Repackage and install ComfyUI before nodes appear.'],
    noMatchingNodes: ['节点 Profile 与已发布镜像不匹配。检查节点 Profile 与安装包里的镜像清单。', 'No node Profile matches the published images. Check the node Profile and the installed image list.'],
    nodeNotApproved: ['该节点未对本应用放行。', 'This node is not approved for the application.'],
    notReady: ['该节点还没有已审批的计算 Agent，或心跳已过期。去 V-Scheduler 节点管理补审批。', 'No approved compute agent on this node, or its heartbeat expired. Approve it in V-Scheduler node management.'],
    notAdvertised: ['该节点未声明这个模型。检查 worker 的 capabilities。', 'The node does not advertise this model. Check the worker capabilities.'],
    tasksActive: ['该部署仍有排队或执行中的任务，稍后再试。', 'The deployment still has queued or running work. Try again later.'],
    bindingConflict: ['该模型的预算登记与已有记录不同。删掉旧登记后重试。', 'The budget differs from the existing binding. Remove the old one and retry.'],
    modelNotRegistered: ['模型还没登记。', 'The model is not registered yet.'],
    stateConflict: ['该部署状态已变化，刷新后再操作。', 'The deployment state changed. Refresh and retry.'],
    busy: ['该部署正在处理另一个操作。', 'Another operation is running on this deployment.'],
    startFailed: ['worker 启动失败。', 'The worker failed to start.'],
    cleanupFailed: ['清理节点上的 worker 失败。', 'Cleanup on the node failed.'],
    confirmRemove: ['删除这个部署？节点上的 worker 会被移除。', 'Delete this deployment? The worker is removed from the node.']
  }
  const t = (key) => words[key][zh ? 0 : 1]
  const codes = {
    UNAUTHENTICATED: 'rejected', UNAUTHORIZED: 'rejected', CREDENTIAL_REVOKED: 'rejected',
    UNREACHABLE: 'unreachable', INVALID_RESPONSE: 'invalidResponse',
    NO_NODES: 'noNodes', NO_PUBLISHED_IMAGES: 'noPublishedImages',
    NO_MATCHING_NODES: 'noMatchingNodes',
    NODE_NOT_APPROVED: 'nodeNotApproved',
    BACKEND_EXECUTOR_TARGET_NOT_READY: 'notReady',
    BACKEND_IMAGE_NOT_PUBLISHED: 'noPublishedImages',
    BACKEND_MODEL_NOT_ADVERTISED: 'notAdvertised',
    BACKEND_TASKS_ACTIVE: 'tasksActive',
    BACKEND_STATE_CONFLICT: 'stateConflict',
    BACKEND_BUSY: 'busy',
    BACKEND_START_FAILED: 'startFailed',
    BACKEND_CLEANUP_FAILED: 'cleanupFailed',
    BACKEND_WEIGHT_CLEANUP_FAILED: 'cleanupFailed',
    BACKEND_MODEL_BINDING_CONFLICT: 'bindingConflict',
    COMPUTE_MODEL_NOT_REGISTERED: 'modelNotRegistered',
    MODEL_HUB_UNREACHABLE: 'modelHubUnreachable'
  }
  const explain = (code, fallback = '') =>
    codes[code] ? t(codes[code]) : (code ? t('failed') + code : fallback)

  const style = document.createElement('style')
  style.textContent = `
    .vos-compute { display: flex; flex-direction: column; gap: .7rem; padding: .6rem; font-size: 13px; }
    .vos-compute section { display: flex; flex-direction: column; gap: .5rem;
      border: 1px solid var(--border-color, #484e5b); border-radius: 8px; padding: 10px 12px; }
    .vos-compute h3 { display: flex; align-items: center; justify-content: space-between; gap: .5rem;
      margin: 0; font-size: 13px; font-weight: 600; }
    .vos-compute p { margin: 0; }
    .vos-compute .muted { opacity: .7; }
    .vos-compute .fields { display: grid; grid-template-columns: 1fr 1fr; gap: .5rem; }
    .vos-compute label { display: flex; flex-direction: column; gap: .2rem; font-size: 12px; }
    .vos-compute input { padding: .3rem .4rem; font: inherit; color: inherit; border-radius: 6px;
      border: 1px solid var(--border-color, #484e5b); background: var(--comfy-input-bg, #1b1d23); }
    .vos-compute table { width: 100%; border-collapse: collapse; }
    .vos-compute th { padding: .3rem .4rem; font-size: 12px; font-weight: 600; text-align: left; opacity: .8;
      white-space: nowrap; border-bottom: 1px solid var(--border-color, #484e5b); }
    .vos-compute td { padding: .35rem .4rem; vertical-align: middle; overflow-wrap: anywhere;
      border-bottom: 1px solid color-mix(in srgb, currentColor 12%, transparent); }
    .vos-compute tbody tr:hover { background: color-mix(in srgb, currentColor 6%, transparent); }
    .vos-compute .empty { opacity: .7; }
    .vos-compute .actions { display: flex; flex-wrap: wrap; gap: .3rem; align-items: center; justify-content: flex-end; }
    .vos-compute .actions input, .vos-compute .actions select { width: 10rem; }
    .vos-compute select { padding: .3rem .4rem; font: inherit; color: inherit; border-radius: 6px;
      border: 1px solid var(--border-color, #484e5b); background: var(--comfy-input-bg, #1b1d23); }
    .vos-compute button { padding: .25rem .6rem; font: inherit; color: inherit; cursor: pointer; border-radius: 6px;
      border: 1px solid var(--border-color, #484e5b); background: var(--comfy-input-bg, #2c3038); }
    .vos-compute button:hover { background: color-mix(in srgb, currentColor 14%, transparent); }
    .vos-compute button.primary { color: #fff; border-color: transparent; background: var(--p-primary-color, #196ac8); }
    .vos-compute button.danger { color: #e05c5c; border-color: color-mix(in srgb, #e05c5c 45%, transparent); }
    .vos-compute .row { display: flex; gap: .4rem; align-items: center; }
    .vos-compute .error { color: #e05c5c; }
    .vos-compute .ok { color: #4caf50; }
    .vos-dialog { padding: 0; width: min(760px, 92vw); max-height: 86vh; overflow: auto; border-radius: 12px;
      color: var(--fg-color, #e5e5e5); background: var(--comfy-menu-bg, #22242b); border: 1px solid var(--border-color, #484e5b); }
    .vos-dialog::backdrop { background: #0007; }
    .vos-dialog > header { position: sticky; top: 0; z-index: 1; display: flex; align-items: center;
      justify-content: space-between; gap: 1rem; padding: 12px 16px; background: inherit;
      border-bottom: 1px solid var(--border-color, #484e5b); }
    .vos-dialog > header h2 { margin: 0; font-size: 15px; font-weight: 600; }
    .vos-dialog > header button { padding: .1rem .35rem; font-size: 15px; cursor: pointer; color: inherit;
      background: transparent; border: 0; }
  `
  document.head.append(style)

  async function call(method, path, body) {
    const response = await fetch(base + path, {
      method,
      headers: body ? { 'Content-Type': 'application/json' } : undefined,
      body: body ? JSON.stringify(body) : undefined
    })
    if (response.status === 401) throw new Error(t('signIn'))
    if (response.status === 403) throw new Error(t('admin'))
    const text = await response.text()
    let result = {}
    try { result = text ? JSON.parse(text) : {} } catch (ignored) { result = {} }
    if (!response.ok) {
      const error = new Error(explain(result.code, response.status + ': ' + (text || '')))
      error.code = result.code
      throw error
    }
    return result
  }

  function cell(row, text) {
    const td = document.createElement('td')
    td.textContent = text
    row.append(td)
    return td
  }

  function head(table, labels) {
    const thead = document.createElement('thead')
    const row = document.createElement('tr')
    for (const label of labels) {
      const th = document.createElement('th')
      th.textContent = label
      row.append(th)
    }
    thead.append(row)
    table.prepend(thead)
  }

  function row(body) {
    const tr = document.createElement('tr')
    body.append(tr)
    return tr
  }

  function section(title) {
    const box = document.createElement('section')
    const heading = document.createElement('h3')
    const label = document.createTextNode(title)
    heading.append(label)
    box.append(heading)
    return { box, heading, label }
  }

  function emptyRow(body, text, columns) {
    const cellNode = document.createElement('td')
    cellNode.colSpan = columns
    cellNode.className = 'empty'
    cellNode.textContent = text
    row(body).append(cellNode)
  }

  function buildPanel() {
    const panel = document.createElement('div')
    panel.className = 'vos-compute'

    const status = document.createElement('p')
    status.className = 'muted'
    const error = document.createElement('p')
    error.className = 'error'

    const connection = section(t('credential'))
    const credentialInfo = document.createElement('p')
    credentialInfo.className = 'muted'
    const fields = document.createElement('div')
    fields.className = 'fields'
    const urlLabel = document.createElement('label')
    urlLabel.textContent = t('url')
    const urlInput = document.createElement('input')
    urlInput.type = 'url'
    urlInput.placeholder = 'http://v-scheduler:38120/api/v1'
    urlLabel.append(urlInput)
    const tokenLabel = document.createElement('label')
    tokenLabel.textContent = t('token')
    const tokenInput = document.createElement('input')
    tokenInput.type = 'password'
    tokenInput.autocomplete = 'off'
    tokenLabel.append(tokenInput)
    fields.append(urlLabel, tokenLabel)
    const credentialRow = document.createElement('div')
    credentialRow.className = 'row'
    const saveButton = document.createElement('button')
    saveButton.type = 'button'
    saveButton.className = 'primary'
    saveButton.textContent = t('save')
    const testButton = document.createElement('button')
    testButton.type = 'button'
    testButton.textContent = t('test')
    credentialRow.append(saveButton, testButton)
    const credentialError = document.createElement('p')
    credentialError.className = 'error'
    const credentialOk = document.createElement('p')
    credentialOk.className = 'ok'
    connection.box.append(credentialInfo, fields, credentialRow, credentialError, credentialOk)

    const workers = section(t('worker'))
    const refresh = document.createElement('button')
    refresh.type = 'button'
    refresh.textContent = t('refresh')
    workers.heading.append(refresh)
    const nodesBody = document.createElement('tbody')
    const nodesTable = document.createElement('table')
    nodesTable.append(nodesBody)
    head(nodesTable, [t('node'), t('profile'), t('image'), ''])
    workers.box.append(nodesTable)

    const deployments = section(t('deployments'))
    const deploymentsBody = document.createElement('tbody')
    const deploymentsTable = document.createElement('table')
    deploymentsTable.append(deploymentsBody)
    head(deploymentsTable, [t('node'), t('state'), t('endpoint'), ''])
    deployments.box.append(deploymentsTable)

    panel.append(status, error, connection.box, workers.box, deployments.box)

    const run = (action) => action().then(load).catch((exc) => { error.textContent = exc.message })
    let readyModels = []

    function showCredential(state) {
      const when = state.saved_at ? new Date(state.saved_at * 1000).toLocaleString() : ''
      credentialInfo.textContent = state.configured
        ? `${t('configured')} · ${t('source')}: ${state.source}${when ? ' · ' + t('savedAt') + ' ' + when : ''}`
        : t('missing')
      if (state.url) urlInput.value = state.url
      tokenInput.value = ''
      tokenInput.placeholder = state.configured ? t('replaceHint') : ''
    }

    function drawNodes(nodes) {
      nodesBody.replaceChildren()
      workers.label.nodeValue = `${t('worker')} (${nodes.length})`
      if (!nodes.length) {
        emptyRow(nodesBody, t('emptyNodes'), 4)
        return
      }
      for (const node of nodes) {
        const line = row(nodesBody)
        cell(line, node.name)
        cell(line, node.profile)
        cell(line, node.image)
        const button = document.createElement('button')
        button.type = 'button'
        button.className = 'primary'
        button.textContent = t('deploy')
        button.onclick = () => run(() => call('POST', 'compute/deployments',
          { kind: node.kind, node_id: node.id }))
        const actions = cell(line, '')
        actions.className = 'actions'
        actions.append(button)
      }
    }

    function modelPicker() {
      const select = document.createElement('select')
      if (!readyModels.length) {
        select.add(new Option(t('noModels'), ''))
        select.disabled = true
        return select
      }
      select.add(new Option(t('chooseModel'), ''))
      for (const id of readyModels) select.add(new Option(id, id))
      return select
    }

    function drawDeployments(items) {
      deploymentsBody.replaceChildren()
      deployments.label.nodeValue = `${t('deployments')} (${items.length})`
      if (!items.length) {
        emptyRow(deploymentsBody, t('emptyDeployments'), 4)
        return
      }
      for (const item of items) {
        const line = row(deploymentsBody)
        cell(line, item.target_name)
        cell(line, item.weight_reconfiguring ? t('weightsSwitch') : item.last_error ? item.state + ' · ' + item.last_error : item.state)
        cell(line, item.endpoint || '')
        const actions = cell(line, '')
        actions.className = 'actions'
        const change = (action, label) => {
          const button = document.createElement('button')
          button.type = 'button'
          button.textContent = label
          button.onclick = () => run(() => call(
            'POST', 'compute/deployments/' + item.id + '/' + action))
          actions.append(button)
        }
        if (item.state === 'running' || item.state === 'pending') change('stop', t('stop'))
        if (item.state === 'stopped' || item.state === 'failed') change('start', t('start'))
        if (item.state === 'running' && !item.weight_reconfiguring) {
          if (item.weight_policy === 'nfs') {
            const info = document.createElement('span')
            info.textContent = t('nfsAutomatic')
            actions.append(info)
          } else {
            const local = item.weight_policy === 'local'
            const model = local ? document.createElement('input') : modelPicker()
            if (local) {
              model.placeholder = 'hf://owner/repo'
              model.setAttribute('aria-label', t('model'))
            }
            const register = document.createElement('button')
            register.type = 'button'
            register.textContent = t(local ? 'downloadOnNode' : 'register')
            register.disabled = !model.value
            model.oninput = () => { register.disabled = !model.value.trim() }
            register.onclick = () => run(() => call('POST', 'compute/models',
              { deployment_id: item.id, model_id: model.value.trim() }))
            actions.append(model, register)
          }
          for (const id of item.registered_models || []) {
            const model = document.createElement('span')
            model.textContent = id
            actions.append(model)
          }
          for (const job of item.downloads || []) {
            const progress = document.createElement('span')
            progress.textContent = [job.model_id, job.phase,
              job.bytes_total > 0 ? Math.floor(100 * (job.bytes_received || 0) / job.bytes_total) + '%' : '',
              job.error_code || ''].filter(Boolean).join(' · ')
            actions.append(progress)
          }
        }
        const remove = document.createElement('button')
        remove.type = 'button'
        remove.className = 'danger'
        remove.textContent = t('remove')
        remove.onclick = () => {
          if (!window.confirm(t('confirmRemove'))) return
          run(() => call('DELETE', 'compute/deployments/' + item.id))
        }
        actions.append(remove)
      }
    }

    async function loadRows() {
      // A missing model list must not hide the nodes and deployments.
      try {
        readyModels = (await call('GET', 'compute/models')).models
      } catch (exc) {
        readyModels = []
        error.textContent = exc.message
      }
      const data = await call('GET', 'compute/nodes')
      drawNodes(data.nodes || [])
      drawDeployments(data.deployments || [])
    }

    async function load() {
      error.textContent = ''
      credentialError.textContent = ''
      credentialOk.textContent = ''
      status.textContent = t('loading')
      let state
      try {
        state = await call('GET', 'compute/credential')
      } catch (exc) {
        status.textContent = ''
        credentialInfo.textContent = exc.message
        return
      }
      showCredential(state)
      if (!state.configured) {
        nodesBody.replaceChildren()
        deploymentsBody.replaceChildren()
        status.textContent = t('missing')
        return
      }
      try {
        await loadRows()
        status.textContent = t('ready')
      } catch (exc) {
        status.textContent = ''
        error.textContent = exc.message
      }
    }

    saveButton.onclick = async () => {
      credentialError.textContent = ''
      credentialOk.textContent = t('saving')
      try {
        const saved = await call('PUT', 'compute/credential',
          { url: urlInput.value.trim(), token: tokenInput.value.trim() })
        showCredential(saved)
        credentialOk.textContent = t('saved')
      } catch (exc) {
        credentialOk.textContent = ''
        credentialError.textContent = exc.message
        return
      }
      try {
        await loadRows()
        status.textContent = t('ready')
      } catch (ignored) {
        status.textContent = ''
      }
    }

    testButton.onclick = async () => {
      credentialError.textContent = ''
      credentialOk.textContent = t('testing')
      try {
        const result = await call('POST', 'compute/credential/test')
        if (!result.ok) throw new Error(explain(result.code))
        credentialOk.textContent = t('connected').replace('%d', result.targets)
      } catch (exc) {
        credentialOk.textContent = ''
        credentialError.textContent = exc.message
        return
      }
      try {
        await loadRows()
        status.textContent = t('ready')
      } catch (ignored) {
        status.textContent = ''
      }
    }

    refresh.onclick = load
    return { element: panel, load }
  }

  let dialog
  let loadPanel

  function openDialog() {
    if (!dialog) {
      dialog = document.createElement('dialog')
      dialog.className = 'vos-dialog'
      dialog.setAttribute('aria-label', t('manage'))
      const header = document.createElement('header')
      const title = document.createElement('h2')
      title.textContent = t('manage')
      const close = document.createElement('button')
      close.type = 'button'
      close.textContent = '✕'
      close.setAttribute('aria-label', t('close'))
      close.onclick = () => dialog.close()
      header.append(title, close)
      const panel = buildPanel()
      loadPanel = panel.load
      dialog.append(header, panel.element)
      dialog.addEventListener('click', (event) => {
        if (event.target === dialog) dialog.close()
      })
      document.body.append(dialog)
    }
    loadPanel()
    if (!dialog.open) dialog.showModal()
  }

  function draw(root) {
    root.replaceChildren()
    openDialog()
  }

  async function start() {
    for (let i = 0; i < 120; i++) {
      const manager = window.comfyAPI?.app?.app?.extensionManager
      if (manager?.registerSidebarTab) {
        manager.registerSidebarTab({
          id: 'vos-compute',
          icon: 'pi pi-server',
          title: t('title'),
          tooltip: t('title'),
          type: 'custom',
          onToggle: () => { openDialog(); return true },
          render: draw
        })
        return
      }
      await new Promise((resolve) => setTimeout(resolve, 250))
    }
    console.warn('VOS compute sidebar tab is unavailable', {
      comfyAPI: window.comfyAPI,
      manager: window.comfyAPI?.app?.app?.extensionManager
    })
  }

  start()
})()
