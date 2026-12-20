const messages = {
  en: {
    menu: 'Run on compute node',
    noPlacements: 'No running compute node',
    failedTitle: 'Remote compute failed',
    missingTitle: 'Remote compute is missing dependencies',
    missingNodes: 'Missing custom nodes',
    missingModels: 'Missing models',
    missingValues: 'Missing options',
    unchanged: 'The canvas was not changed.',
    emptySelection: 'The selection has no executable nodes.',
    disconnected: 'The selection has more than one disconnected group; run them separately.',
    tooManyOutputs: 'The selection has more than 8 outputs; select fewer nodes.',
    tooManyInputs: 'The selection has more than 64 inputs; select fewer nodes.',
    unsupportedType: 'Unsupported boundary data type: ',
    preflightFailed: 'Cannot check the compute node: ',
    queueUnavailable: 'Queue API is not ready.',
    unreachable: 'Cannot reach the compute node.',
    noCredentials: 'V-Scheduler is not configured.',
    unknownPlacement: 'The compute node deployment is gone.',
    unknownDeployment: 'The compute node deployment is unavailable: ',
    noRegionOutput: 'The selection has no downstream output.',
    overlappingRegion: 'The selection overlaps another remote region.',
    mixedRegion: 'The selection spans multiple remote bindings or mixes bound and unbound nodes.',
    invalidSelection: 'Invalid selection',
    selectionCounts: '{inputs} in / {outputs} out',
    selectedCount: '{count} nodes selected',
    completeSelectionTitle: 'Complete selection to {count} nodes',
    recommendDetail: '{count} nodes · {inputs} in / {outputs} out',
    remoteNodeTitle: 'Remote compute · {label}',
    toolbarRunOn: 'Run on',
    toolbarNone: 'Do not run remotely',
    toolbarClear: 'Clear binding',
    toolbarRegion: 'Remote region',
    toolbarUnbound: 'No compute node',
    toolbarMixed: 'Multiple remote bindings',
    toolbarMissing: 'Deployment unavailable',
    toolbarValid: 'Ready for remote',
    completeSelection: 'Complete selection',
    recommendTitle: 'Recommended regions',
    recommendShow: 'Show markers',
    recommendHide: 'Hide markers',
    recommendEmpty: 'No recommended regions',
    recommendCard: 'Recommended',
    recommendNodes: 'nodes',
    sidebarCurrent: 'Current selection',
    sidebarRegions: 'Saved remote regions',
    sidebarNoSelection: 'Select nodes on the canvas, or choose a region below.',
    sidebarNoRegions: 'No saved remote regions yet.',
    sidebarSelect: 'Select and focus',
    sidebarRemove: 'Remove region',
    close: 'Close'
  },
  'zh-CN': {
    menu: '在计算节点执行',
    noPlacements: '没有运行中的计算节点',
    failedTitle: '远程计算失败',
    missingTitle: '远程计算缺少依赖',
    missingNodes: '缺少自定义节点',
    missingModels: '缺少模型',
    missingValues: '缺少选项',
    unchanged: '原画布未改动。',
    emptySelection: '选区内没有可执行的节点。',
    disconnected: '选区包含多个互不相连的节点组，请分别执行。',
    tooManyOutputs: '选区输出超过 8 个，请缩小范围。',
    tooManyInputs: '选区输入超过 64 个，请缩小范围。',
    unsupportedType: '不支持跨计算节点的数据类型：',
    preflightFailed: '无法检查计算节点：',
    queueUnavailable: '队列接口未就绪。',
    unreachable: '无法连接计算节点。',
    noCredentials: 'V-Scheduler 尚未配置。',
    unknownPlacement: '计算节点部署已不可用。',
    unknownDeployment: '计算节点部署已不可用：',
    noRegionOutput: '选区没有连接到下游节点。',
    overlappingRegion: '选区与其他远程选区重叠。',
    mixedRegion: '选区跨多个远程绑定，或混合了已绑定和未绑定节点。',
    invalidSelection: '选区不合法',
    selectionCounts: '{inputs} 输入 / {outputs} 输出',
    selectedCount: '已选 {count} 个节点',
    completeSelectionTitle: '补全为 {count} 个节点的选区',
    recommendDetail: '{count} 个节点 · {inputs} 输入 / {outputs} 输出',
    remoteNodeTitle: '远程计算 · {label}',
    toolbarRunOn: '运行于',
    toolbarNone: '不远程执行',
    toolbarClear: '清除绑定',
    toolbarRegion: '远程选区',
    toolbarUnbound: '未绑定计算节点',
    toolbarMixed: '多个远程绑定',
    toolbarMissing: '部署不可用',
    toolbarValid: '可远程',
    completeSelection: '补全选区',
    recommendTitle: '推荐选区',
    recommendShow: '显示标记',
    recommendHide: '隐藏标记',
    recommendEmpty: '暂无推荐选区',
    recommendCard: '推荐',
    recommendNodes: '个节点',
    sidebarCurrent: '当前选区',
    sidebarRegions: '已保存的远程选区',
    sidebarNoSelection: '在画布框选节点，或从下方选区列表选择。',
    sidebarNoRegions: '还没有保存的远程选区。',
    sidebarSelect: '选择并定位',
    sidebarRemove: '移除选区',
    close: '关闭'
  },
  'zh-TW': {
    menu: '在計算節點執行',
    noPlacements: '沒有執行中的計算節點',
    failedTitle: '遠端計算失敗',
    missingTitle: '遠端計算缺少相依項目',
    missingNodes: '缺少自訂節點',
    missingModels: '缺少模型',
    missingValues: '缺少選項',
    unchanged: '原畫布未變更。',
    emptySelection: '選區內沒有可執行的節點。',
    disconnected: '選區包含多個互不相連的節點群組，請分別執行。',
    tooManyOutputs: '選區輸出超過 8 個，請縮小範圍。',
    tooManyInputs: '選區輸入超過 64 個，請縮小範圍。',
    unsupportedType: '不支援跨計算節點的資料類型：',
    preflightFailed: '無法檢查計算節點：',
    queueUnavailable: '佇列介面尚未就緒。',
    unreachable: '無法連線至計算節點。',
    noCredentials: 'V-Scheduler 尚未設定。',
    unknownPlacement: '計算節點部署已不可用。',
    unknownDeployment: '計算節點部署已不可用：',
    noRegionOutput: '選區沒有連接到下游節點。',
    overlappingRegion: '選區與其他遠端選區重疊。',
    mixedRegion: '選區跨越多個遠端綁定，或混合了已綁定和未綁定節點。',
    invalidSelection: '選區不合法',
    selectionCounts: '{inputs} 輸入 / {outputs} 輸出',
    selectedCount: '已選 {count} 個節點',
    completeSelectionTitle: '補全為 {count} 個節點的選區',
    recommendDetail: '{count} 個節點 · {inputs} 輸入 / {outputs} 輸出',
    remoteNodeTitle: '遠端計算 · {label}',
    toolbarRunOn: '執行於',
    toolbarNone: '不遠端執行',
    toolbarClear: '清除綁定',
    toolbarRegion: '遠端選區',
    toolbarUnbound: '未綁定計算節點',
    toolbarMixed: '多個遠端綁定',
    toolbarMissing: '部署不可用',
    toolbarValid: '可遠端',
    completeSelection: '補全選區',
    recommendTitle: '推薦選區',
    recommendShow: '顯示標記',
    recommendHide: '隱藏標記',
    recommendEmpty: '暫無推薦選區',
    recommendCard: '推薦',
    recommendNodes: '個節點',
    sidebarCurrent: '目前選區',
    sidebarRegions: '已儲存的遠端選區',
    sidebarNoSelection: '在畫布框選節點，或從下方選區清單選擇。',
    sidebarNoRegions: '還沒有儲存的遠端選區。',
    sidebarSelect: '選擇並定位',
    sidebarRemove: '移除選區',
    close: '關閉'
  }
}

const listeners = new Set()
let hooked = false

export function normalizeLocale(value) {
  const raw = String(value || 'en').trim().replace(/_/g, '-').toLowerCase()
  if (raw === 'zh-tw' || raw === 'zh-hk' || raw === 'zh-mo' || raw === 'zh-hant' || raw.startsWith('zh-hant-')) {
    return 'zh-TW'
  }
  if (raw === 'zh' || raw === 'zh-cn' || raw === 'zh-sg' || raw === 'zh-hans' || raw.startsWith('zh-')) {
    return 'zh-CN'
  }
  return raw || 'en'
}

export function locale() {
  hookLocaleChange()
  const setting = window.comfyAPI?.app?.app?.extensionManager?.setting
  const configured = setting?.get?.('Comfy.Locale')
  if (typeof configured === 'string' && configured) return normalizeLocale(configured)
  const documentLocale = document.documentElement?.lang
  if (typeof documentLocale === 'string' && documentLocale && documentLocale !== 'en') {
    return normalizeLocale(documentLocale)
  }
  return normalizeLocale(navigator.language || documentLocale || 'en')
}

function notifyLocale() {
  const current = locale()
  for (const listener of [...listeners]) listener(current)
}

function hookLocaleChange() {
  if (hooked) return
  const setting = window.comfyAPI?.app?.app?.extensionManager?.setting
  if (!setting) return
  hooked = true
  window.addEventListener?.('vos-locale-change', notifyLocale)
  if (typeof setting.onSettingChanged === 'function') {
    setting.onSettingChanged((event) => {
      if (event?.id === 'Comfy.Locale') notifyLocale()
    })
    return
  }
  let previous = locale()
  const timer = setInterval(() => {
    const current = locale()
    if (current === previous) return
    previous = current
    for (const listener of [...listeners]) listener(current)
  }, 1000)
  timer?.unref?.()
}

export function onLocaleChange(listener) {
  listeners.add(listener)
  hookLocaleChange()
  return () => listeners.delete(listener)
}

export function translate(catalog, key, params = {}) {
  const current = locale()
  const active = catalog[current] || catalog.en
  const template = active?.[key] ?? catalog.en?.[key] ?? key
  return template.replace(/\{(\w+)\}/g, (match, name) =>
    params[name] !== undefined ? String(params[name]) : match)
}

export function t(key, params) {
  return translate(messages, key, params)
}
