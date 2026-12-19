// Node deployment panel rendered in the ComfyUI sidebar.
(() => {
  const base = '/app/com.ictrek.comfyui/'
  const zh = /^zh(?:[-_]|$)/i.test(navigator.language)
  const words = {
    title: ['远程计算', 'Remote compute'],
    deployTab: ['节点部署', 'Node deployment'],
    regionsTab: ['远程选区', 'Remote regions'],
    regionsUnavailable: ['远程选区模块未加载。', 'Remote regions are unavailable.'],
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
    deploy: ['部署', 'Deploy'],
    remove: ['删除', 'Remove'],
    weightsAutomatic: ['模型来自节点共享目录', 'Models come from the node share'],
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
    tasksActive: ['该部署仍有排队或执行中的任务，稍后再试。', 'The deployment still has queued or running work. Try again later.'],
    stateConflict: ['该部署状态已变化，刷新后再操作。', 'The deployment state changed. Refresh and retry.'],
    busy: ['该部署正在处理另一个操作。', 'Another operation is running on this deployment.'],
    startFailed: ['worker 启动失败。', 'The worker failed to start.'],
    cleanupFailed: ['清理节点上的 worker 失败。', 'Cleanup on the node failed.'],
    confirmRemove: ['删除这个部署？节点上的 worker 会被移除。', 'Delete this deployment? The worker is removed from the node.'],
    openDistributed: ['打开 Distributed 控制面板', 'Open the Distributed panel'],
    missingDistributed: ['ComfyUI-Distributed 未加载。', 'ComfyUI-Distributed is not loaded.']
  }
  const t = (key) => words[key][zh ? 0 : 1]
  const codes = {
    UNAUTHENTICATED: 'rejected', UNAUTHORIZED: 'rejected', CREDENTIAL_REVOKED: 'rejected',
    UNREACHABLE: 'unreachable', INVALID_RESPONSE: 'invalidResponse',
    NO_NODES: 'noNodes', NO_PUBLISHED_IMAGES: 'noPublishedImages',
    NO_MATCHING_NODES: 'noMatchingNodes',
    NODE_NOT_APPROVED: 'nodeNotApproved',
    BACKEND_IMAGE_NOT_PUBLISHED: 'noPublishedImages',
    BACKEND_TASKS_ACTIVE: 'tasksActive',
    BACKEND_STATE_CONFLICT: 'stateConflict',
    BACKEND_BUSY: 'busy',
    BACKEND_START_FAILED: 'startFailed',
    BACKEND_CLEANUP_FAILED: 'cleanupFailed',
    BACKEND_WEIGHT_CLEANUP_FAILED: 'cleanupFailed'
  }
  const explain = (code, fallback = '') =>
    codes[code] ? t(codes[code]) : (code ? t('failed') + code : fallback)

  const style = document.createElement('style')
  style.textContent = `
    .vos-compute-shell {
      --vos-panel: var(--background, var(--p-surface-900, #1b1b1b));
      --vos-surface: color-mix(in srgb, var(--vos-panel) 94%, var(--foreground, #fff));
      --vos-surface-2: color-mix(in srgb, var(--vos-panel) 97%, var(--foreground, #fff));
      --vos-border: color-mix(in srgb, var(--vos-panel) 88%, var(--foreground, #fff));
      --vos-text: var(--foreground, var(--p-text-color, #f4f5f7));
      --vos-muted: var(--muted-foreground, var(--p-text-muted-color, #a0a0a0));
      --vos-control: var(--p-surface-600, #4b4c50);
      --vos-success: #4a7c4a;
      --vos-danger: #7c4a4a;
      display: flex; flex-direction: column; min-height: 100%; font-size: 12px;
      color: var(--vos-text); background: var(--vos-panel);
    }
    .vos-compute-header { position: sticky; top: 0; z-index: 2; display: flex; align-items: center;
      justify-content: space-between; gap: 8px; height: 36px; padding: 0 10px;
      background: var(--vos-panel); border-bottom: 1px solid var(--vos-border); }
    .vos-compute-header h2 { margin: 0; font-size: 11px; font-weight: 500; letter-spacing: .04em;
      text-transform: uppercase; color: var(--vos-text); }
    .vos-compute-header button { display: inline-flex; align-items: center; justify-content: center;
      width: 24px; height: 24px; padding: 0; color: var(--vos-muted); background: transparent;
      border: 0; border-radius: 4px; cursor: pointer; }
    .vos-compute-header button:hover { color: var(--vos-text);
      background: color-mix(in srgb, var(--vos-control) 45%, transparent); }
    .vos-compute-tabs { position: sticky; top: 36px; z-index: 2; display: flex; gap: 4px;
      padding: 8px 12px; background: var(--vos-panel); border-bottom: 1px solid var(--vos-border); }
    .vos-compute-tab { flex: 1; display: inline-flex; align-items: center; justify-content: center; gap: 5px;
      height: 28px; padding: 0 8px; font: inherit; font-size: 11px; font-weight: 500; color: var(--vos-muted);
      cursor: pointer; border: 1px solid transparent; border-radius: 4px; background: transparent;
      transition: color .2s, background-color .2s, border-color .2s; }
    .vos-compute-tab:hover { color: var(--vos-text);
      background: color-mix(in srgb, var(--vos-control) 35%, transparent); }
    .vos-compute-tab.active { color: var(--vos-text); background: var(--vos-surface);
      border-color: var(--vos-border); }
    .vos-compute-tab:focus-visible { outline: 2px solid var(--primary, #3b82f6); outline-offset: 1px; }
    .vos-compute[hidden] { display: none; }
    .vos-compute { display: flex; flex-direction: column; gap: 12px; padding: 12px; min-width: 0; }
    .vos-compute section { display: flex; flex-direction: column; gap: 10px; min-width: 0; padding: 10px;
      border-radius: 8px; background: var(--vos-surface); border: 1px solid var(--vos-border);
      box-shadow: 0 1px 3px rgba(0, 0, 0, .25); }
    .vos-compute h3 { display: flex; align-items: center; justify-content: space-between; gap: 8px;
      margin: 0; font-size: 12px; font-weight: 600; color: var(--vos-text); }
    .vos-section-title { display: inline-flex; align-items: center; gap: 6px; min-width: 0; }
    .vos-section-icon { font-size: 14px; color: var(--vos-muted); opacity: .9; }
    .vos-compute p { margin: 0; }
    .vos-compute .muted { color: var(--vos-muted); font-size: 11px; line-height: 1.4; }
    .vos-compute .status { align-self: stretch; display: flex; align-items: center; justify-content: center;
      gap: 6px; padding: 5px 10px; border-radius: 4px; font-size: 11px; line-height: 1.2;
      color: var(--vos-muted); background: color-mix(in srgb, var(--vos-control) 30%, transparent);
      border: 1px solid color-mix(in srgb, var(--vos-border) 70%, transparent); }
    .vos-compute .status:empty { display: none; }
    .vos-compute .status::before { content: ''; width: 6px; height: 6px; border-radius: 50%;
      background: currentColor; opacity: .8; }
    .vos-compute .status.vos-status-ok { color: #6bd06b;
      border-color: color-mix(in srgb, var(--vos-success) 55%, transparent); }
    .vos-compute .status.vos-status-warn { color: #f0ad4e;
      border-color: color-mix(in srgb, #f0ad4e 45%, transparent); }
    .vos-compute .status.vos-status-loading::before { animation: vos-pulse 1.2s ease-in-out infinite; }
    @keyframes vos-pulse {
      0%, 100% { opacity: 1; transform: scale(.85); }
      50% { opacity: .35; transform: scale(1.15); }
    }
    .vos-compute .fields { display: grid; grid-template-columns: 1fr; gap: 8px; }
    .vos-compute label { display: flex; flex-direction: column; gap: 4px; min-width: 0;
      font-size: 11px; font-weight: 500; color: var(--vos-muted); }
    .vos-compute input, .vos-compute select { box-sizing: border-box; min-width: 0; width: 100%; height: 28px;
      padding: 0 8px; font: inherit; font-size: 12px; color: var(--vos-text); outline: none;
      border-radius: 4px; border: 1px solid var(--vos-border);
      background: var(--vos-surface-2); transition: border-color .2s, box-shadow .2s; }
    .vos-compute input::placeholder { color: var(--vos-muted); opacity: .75; }
    .vos-compute input:focus, .vos-compute select:focus {
      border-color: var(--primary, #3b82f6); box-shadow: 0 0 0 1px var(--primary, #3b82f6); }
    .vos-list { display: flex; flex-direction: column; gap: 8px; }
    .vos-item { display: flex; align-items: flex-start; gap: 8px; min-width: 0; padding: 8px 10px;
      border-radius: 4px; background: var(--vos-surface-2);
      border: 1px solid color-mix(in srgb, var(--vos-border) 80%, transparent);
      transition: background-color .2s ease, border-color .2s ease; }
    .vos-item:hover { background: color-mix(in srgb, var(--vos-surface-2) 92%, var(--vos-text));
      border-color: color-mix(in srgb, var(--vos-border) 65%, var(--vos-text)); }
    .vos-item-main { display: flex; flex-direction: column; gap: 3px; min-width: 0; flex: 1; }
    .vos-item-line { display: flex; align-items: center; gap: 6px; min-width: 0; }
    .vos-item-title { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
      font-size: 12px; font-weight: 600; color: var(--vos-text); }
    .vos-item-detail { overflow-wrap: anywhere; font-size: 11px; line-height: 1.35;
      color: var(--vos-muted); }
    .vos-item-main .vos-item-detail { display: -webkit-box; -webkit-box-orient: vertical;
      -webkit-line-clamp: 2; overflow: hidden; }
    .vos-mono { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 10.5px; }
    .vos-badge { display: inline-flex; align-items: center; gap: 4px; flex-shrink: 0; max-width: 48%;
      padding: 1px 6px; border-radius: 4px; font-size: 10px; line-height: 15px; font-weight: 500;
      color: var(--vos-muted); background: color-mix(in srgb, var(--vos-control) 40%, transparent);
      border: 1px solid color-mix(in srgb, var(--vos-border) 75%, transparent);
      overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .vos-state::before { content: ''; width: 5px; height: 5px; border-radius: 50%; background: currentColor; }
    .vos-tone-ok { color: #6bd06b; border-color: color-mix(in srgb, var(--vos-success) 55%, transparent);
      background: color-mix(in srgb, var(--vos-success) 22%, transparent); }
    .vos-tone-warn { color: #f0ad4e; border-color: color-mix(in srgb, #f0ad4e 45%, transparent);
      background: color-mix(in srgb, #f0ad4e 14%, transparent); }
    .vos-tone-danger { color: #e38888; border-color: color-mix(in srgb, var(--vos-danger) 65%, transparent);
      background: color-mix(in srgb, var(--vos-danger) 24%, transparent); }
    .vos-deployment { flex-direction: column; align-items: stretch; }
    .vos-deployment .vos-item-line { justify-content: space-between; }
    .vos-deployment .vos-badge { max-width: 60%; }
    .vos-item-actions { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
    .vos-deployment > .vos-item-actions { margin-top: 2px; }
    .vos-compute .row { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; margin-top: 2px; }
    .vos-compute .row button { min-width: 64px; }
    .vos-compute .error:empty, .vos-compute .ok:empty { display: none; }
    .vos-compute .error { color: #e38888; }
    .vos-compute .error:not(:empty), .vos-compute .ok:not(:empty) { padding: 6px 8px;
      border-radius: 4px; font-size: 11px; line-height: 1.35; overflow-wrap: anywhere; }
    .vos-compute .error:not(:empty) {
      background: color-mix(in srgb, var(--vos-danger) 24%, transparent);
      border: 1px solid color-mix(in srgb, var(--vos-danger) 60%, transparent); }
    .vos-compute .ok { color: #6bd06b; }
    .vos-compute .ok:not(:empty) {
      background: color-mix(in srgb, var(--vos-success) 22%, transparent);
      border: 1px solid color-mix(in srgb, var(--vos-success) 50%, transparent); }
    .vos-empty { padding: 16px 10px; border-radius: 4px; text-align: center; font-size: 11px;
      line-height: 1.45; color: var(--vos-muted); background: transparent;
      border: 1px dashed color-mix(in srgb, var(--vos-border) 85%, transparent); }
    .vos-compute button { display: inline-flex; align-items: center; justify-content: center; gap: 5px;
      height: 26px; padding: 0 12px; font: inherit; font-size: 11px; font-weight: 500; line-height: 1;
      color: #fff; cursor: pointer; white-space: nowrap; border: 0; border-radius: 4px;
      background: var(--vos-control); transition: filter .2s, opacity .2s; }
    .vos-compute button:hover { filter: brightness(1.18); }
    .vos-compute button:disabled { opacity: .6; cursor: not-allowed; }
    .vos-compute button:focus-visible { outline: 2px solid var(--primary, #3b82f6); outline-offset: 1px; }
    .vos-compute button.primary { background: var(--vos-success); }
    .vos-compute button.danger { background: var(--vos-danger); }
    .vos-compute h3 button { height: 22px; padding: 0 8px; font-size: 10.5px; }
    .vos-icon { font-size: 13px; line-height: 1; flex-shrink: 0; }
    @media (prefers-reduced-motion: reduce) {
      .vos-compute .status.vos-status-loading::before { animation: none; }
      .vos-compute button, .vos-item, .vos-compute input, .vos-compute select { transition: none; }
    }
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

  function makeButton(className, iconName, label, onClick) {
    const button = document.createElement('button')
    button.type = 'button'
    if (className) button.className = className
    const icon = document.createElement('i')
    icon.className = `vos-icon icon-[lucide--${iconName}]`
    icon.setAttribute('aria-hidden', 'true')
    const text = document.createElement('span')
    text.textContent = label
    button.append(icon, text)
    if (onClick) button.onclick = onClick
    return button
  }

  function section(title, iconName) {
    const box = document.createElement('section')
    const heading = document.createElement('h3')
    const group = document.createElement('span')
    group.className = 'vos-section-title'
    const icon = document.createElement('i')
    icon.className = `vos-section-icon icon-[lucide--${iconName}]`
    icon.setAttribute('aria-hidden', 'true')
    const label = document.createElement('span')
    label.textContent = title
    group.append(icon, label)
    heading.append(group)
    box.append(heading)
    return { box, heading, label }
  }

  function emptyState(text) {
    const empty = document.createElement('div')
    empty.className = 'vos-empty'
    empty.textContent = text
    return empty
  }

  function stateTone(state) {
    if (state === 'running') return 'ok'
    if (state === 'failed' || state === 'cleanup_failed') return 'danger'
    if (state === 'pending' || state === 'stopping' || state === 'deleting') return 'warn'
    return 'muted'
  }

  function buildPanel() {
    const shell = document.createElement('div')
    shell.className = 'vos-compute-shell'
    const header = document.createElement('div')
    header.className = 'vos-compute-header'
    const title = document.createElement('h2')
    title.textContent = t('title')
    const close = document.createElement('button')
    close.type = 'button'
    close.setAttribute('aria-label', t('close'))
    const closeIcon = document.createElement('i')
    closeIcon.className = 'vos-icon icon-[lucide--x]'
    closeIcon.setAttribute('aria-hidden', 'true')
    close.append(closeIcon)
    close.onclick = () => {
      const tabs = sidebarTabStore()
      if (tabs) tabs.activeSidebarTabId = null
    }
    header.append(title, close)
    const tabs = document.createElement('div')
    tabs.className = 'vos-compute-tabs'
    tabs.setAttribute('role', 'tablist')
    const deployTab = document.createElement('button')
    deployTab.type = 'button'
    deployTab.className = 'vos-compute-tab active'
    deployTab.setAttribute('role', 'tab')
    deployTab.setAttribute('aria-selected', 'true')
    const deployIcon = document.createElement('i')
    deployIcon.className = 'vos-icon icon-[lucide--server]'
    deployIcon.setAttribute('aria-hidden', 'true')
    const deployLabel = document.createElement('span')
    deployLabel.textContent = t('deployTab')
    deployTab.append(deployIcon, deployLabel)
    const regionsTab = document.createElement('button')
    regionsTab.type = 'button'
    regionsTab.className = 'vos-compute-tab'
    regionsTab.setAttribute('role', 'tab')
    regionsTab.setAttribute('aria-selected', 'false')
    const regionsIcon = document.createElement('i')
    regionsIcon.className = 'vos-icon icon-[lucide--workflow]'
    regionsIcon.setAttribute('aria-hidden', 'true')
    const regionsLabel = document.createElement('span')
    regionsLabel.textContent = t('regionsTab')
    regionsTab.append(regionsIcon, regionsLabel)
    tabs.append(deployTab, regionsTab)
    const panel = document.createElement('div')
    panel.className = 'vos-compute'
    const regionsPane = document.createElement('div')
    regionsPane.className = 'vos-compute vos-compute-regions'
    regionsPane.hidden = true

    const status = document.createElement('p')
    status.className = 'status'
    const error = document.createElement('p')
    error.className = 'error'

    const connection = section(t('credential'), 'link')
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
    const saveButton = makeButton('primary', 'check', t('save'))
    const testButton = makeButton('', 'activity', t('test'))
    credentialRow.append(saveButton, testButton)
    const credentialError = document.createElement('p')
    credentialError.className = 'error'
    const credentialOk = document.createElement('p')
    credentialOk.className = 'ok'
    connection.box.append(credentialInfo, fields, credentialRow, credentialError, credentialOk)

    const workers = section(t('worker'), 'server')
    const refresh = makeButton('', 'refresh-cw', t('refresh'))
    workers.heading.append(refresh)
    const nodesList = document.createElement('div')
    nodesList.className = 'vos-list'
    workers.box.append(nodesList)

    const deployments = section(t('deployments'), 'activity')
    const deploymentsList = document.createElement('div')
    deploymentsList.className = 'vos-list'
    deployments.box.append(deploymentsList)

    panel.append(status, error, connection.box, workers.box, deployments.box)

    const footer = document.createElement('div')
    footer.className = 'footer'
    const distributed = makeButton('', 'external-link', t('openDistributed'), () => {
      const tabs = sidebarTabStore()
      if (!tabs?.sidebarTabs?.some((tab) => tab.id === 'distributed')) {
        error.textContent = t('missingDistributed')
        return
      }
      error.textContent = ''
      // Set the active tab rather than toggling it, which would close an open one.
      tabs.activeSidebarTabId = 'distributed'
    })
    footer.append(distributed)
    panel.append(footer)
    shell.append(header, tabs, panel, regionsPane)

    let activeTab = 'deploy'
    function showTab(name = activeTab) {
      activeTab = name
      const deploy = name === 'deploy'
      panel.hidden = !deploy
      regionsPane.hidden = deploy
      deployTab.classList.toggle('active', deploy)
      regionsTab.classList.toggle('active', !deploy)
      deployTab.setAttribute('aria-selected', String(deploy))
      regionsTab.setAttribute('aria-selected', String(!deploy))
      if (deploy) {
        window.vosRemoteSelection?.unmount?.(regionsPane)
        return
      }
      const regions = window.vosRemoteSelection
      if (regions?.mount) regions.mount(regionsPane)
      else regionsPane.replaceChildren(emptyState(t('regionsUnavailable')))
    }
    deployTab.onclick = () => showTab('deploy')
    regionsTab.onclick = () => showTab('regions')

    const run = (action) => action().then(load).catch((exc) => { error.textContent = exc.message })

    function setStatus(text, tone = '') {
      status.textContent = text
      status.className = tone ? `status vos-status-${tone}` : 'status'
    }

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
      nodesList.replaceChildren()
      workers.label.textContent = `${t('worker')} (${nodes.length})`
      if (!nodes.length) {
        nodesList.append(emptyState(t('emptyNodes')))
        return
      }
      for (const node of nodes) {
        const item = document.createElement('div')
        item.className = 'vos-item'
        const main = document.createElement('div')
        main.className = 'vos-item-main'
        const line = document.createElement('div')
        line.className = 'vos-item-line'
        const name = document.createElement('span')
        name.className = 'vos-item-title'
        name.textContent = node.name
        name.title = node.name
        line.append(name)
        if (node.profile) {
          const profile = document.createElement('span')
          profile.className = 'vos-badge'
          profile.textContent = node.profile
          profile.title = `${t('profile')}: ${node.profile}`
          line.append(profile)
        }
        const image = document.createElement('div')
        image.className = 'vos-item-detail vos-mono'
        image.textContent = node.image
        image.title = node.image
        main.append(line, image)
        const deploy = makeButton('primary', 'play', t('deploy'), () => run(() => call(
          'POST', 'compute/deployments', { kind: node.kind, node_id: node.id })))
        item.append(main, deploy)
        nodesList.append(item)
      }
    }

    // A deployment the control plane is still working on becomes running or stopped seconds later.
    let follow
    function followChanges(items) {
      clearTimeout(follow)
      const changing = items.some((item) => item.weight_reconfiguring
        || ['pending', 'stopping', 'deleting'].includes(item.state))
      if (!changing) return
      follow = setTimeout(() => {
        if (!shell.isConnected) return
        loadRows().catch((exc) => { error.textContent = exc.message })
      }, 5000)
    }

    function drawDeployments(items) {
      deploymentsList.replaceChildren()
      deployments.label.textContent = `${t('deployments')} (${items.length})`
      followChanges(items)
      if (!items.length) {
        deploymentsList.append(emptyState(t('emptyDeployments')))
        return
      }
      for (const item of items) {
        const card = document.createElement('div')
        card.className = 'vos-item vos-deployment'
        const line = document.createElement('div')
        line.className = 'vos-item-line'
        const name = document.createElement('span')
        name.className = 'vos-item-title'
        name.textContent = item.target_name
        name.title = item.target_name
        const state = document.createElement('span')
        state.className = `vos-badge vos-state vos-tone-${stateTone(item.state)}`
        state.textContent = item.weight_reconfiguring ? t('weightsSwitch') : item.state
        state.title = state.textContent
        line.append(name, state)
        card.append(line)
        if (item.last_error) {
          const detail = document.createElement('div')
          detail.className = 'vos-item-detail'
          detail.textContent = item.last_error
          detail.title = item.last_error
          card.append(detail)
        }
        if (item.endpoint) {
          const endpoint = document.createElement('div')
          endpoint.className = 'vos-item-detail vos-mono'
          endpoint.textContent = item.endpoint
          endpoint.title = item.endpoint
          card.append(endpoint)
        }
        if (item.state === 'running' && !item.weight_reconfiguring) {
          const info = document.createElement('div')
          info.className = 'vos-item-detail'
          info.textContent = t('weightsAutomatic')
          card.append(info)
          for (const job of item.downloads || []) {
            const progress = document.createElement('div')
            progress.className = 'vos-item-detail vos-mono'
            progress.textContent = [job.model_id, job.phase,
              job.bytes_total > 0 ? Math.floor(100 * (job.bytes_received || 0) / job.bytes_total) + '%' : '',
              job.error_code || ''].filter(Boolean).join(' · ')
            card.append(progress)
          }
        }
        const actions = document.createElement('div')
        actions.className = 'vos-item-actions'
        const change = (action, icon, label, className = '') => {
          actions.append(makeButton(className, icon, label, () => run(() => call(
            'POST', 'compute/deployments/' + item.id + '/' + action))))
        }
        if (item.state === 'running' || item.state === 'pending') change('stop', 'square', t('stop'), 'danger')
        if (item.state === 'stopped' || item.state === 'failed') change('start', 'play', t('start'), 'primary')
        actions.append(makeButton('danger', 'trash-2', t('remove'), () => {
          if (!window.confirm(t('confirmRemove'))) return
          run(() => call('DELETE', 'compute/deployments/' + item.id))
        }))
        card.append(actions)
        deploymentsList.append(card)
      }
    }

    async function loadRows() {
      const data = await call('GET', 'compute/nodes')
      drawNodes(data.nodes || [])
      drawDeployments(data.deployments || [])
    }

    async function load() {
      error.textContent = ''
      credentialError.textContent = ''
      credentialOk.textContent = ''
      setStatus(t('loading'), 'loading')
      let state
      try {
        state = await call('GET', 'compute/credential')
      } catch (exc) {
        setStatus('')
        credentialInfo.textContent = exc.message
        return
      }
      showCredential(state)
      if (!state.configured) {
        nodesList.replaceChildren()
        deploymentsList.replaceChildren()
        setStatus(t('missing'), 'warn')
        return
      }
      try {
        await loadRows()
        setStatus(t('ready'), 'ok')
      } catch (exc) {
        setStatus('')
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
        setStatus(t('ready'), 'ok')
      } catch (ignored) {
        setStatus('')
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
        setStatus(t('ready'), 'ok')
      } catch (ignored) {
        setStatus('')
      }
    }

    refresh.onclick = load
    return { element: shell, load, showTab }
  }

  let panel

  // The sidebar tab store, reached through extensionManager. Its registerSidebarTab takes the tab
  // options; extensionManager.registerSidebarTab forwards only the tab and drops them.
  function sidebarTabStore() {
    const exposed = window.comfyAPI?.app?.app?.extensionManager?.sidebarTab
    return typeof exposed?.toggleSidebarTab === 'function' ? exposed : exposed?.value
  }

  function draw(root) {
    if (!panel) panel = buildPanel()
    root.replaceChildren(panel.element)
    panel.load()
    panel.showTab()
  }

  async function start() {
    for (let i = 0; i < 120; i++) {
      const manager = window.comfyAPI?.app?.app?.extensionManager
      if (manager?.registerSidebarTab) {
        const tab = {
          id: 'vos-compute',
          icon: 'pi pi-cloud-upload',
          title: t('title'),
          tooltip: t('title'),
          type: 'custom',
          render: draw
        }
        const tabs = sidebarTabStore()
        if (tabs?.registerSidebarTab) tabs.registerSidebarTab(tab, { prepend: true })
        else manager.registerSidebarTab(tab)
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
