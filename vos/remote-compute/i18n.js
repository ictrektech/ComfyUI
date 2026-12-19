const chinese = /^zh(?:[-_]|$)/i

export function isChinese() {
  const setting = window.comfyAPI?.app?.app?.extensionManager?.setting
  const locale = setting?.get?.('Comfy.Locale')
  if (typeof locale === 'string' && locale) return chinese.test(locale)
  const documentLocale = document.documentElement?.lang
  if (typeof documentLocale === 'string' && chinese.test(documentLocale)) return true
  return chinese.test(navigator.language || '')
}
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
export const t = (key) => words[key][isChinese() ? 0 : 1]
