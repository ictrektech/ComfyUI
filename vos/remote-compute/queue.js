import { t } from './i18n.js'
import { state } from './state.js'
import { app } from './canvas.js'
import { preflight } from './api.js'
import { refreshPlacements } from './actions.js'
import { dialog, failure } from './ui/dialog.js'
import { hookGraphEvents } from './hooks.js'
import { assignSelection, loadRegions } from './selection/regions.js'
import { rewriteRegions } from './selection/rewrite.js'

function describePlacementError(code) {
  if (code === 'UNREACHABLE') return t('unreachable')
  if (code === 'UNKNOWN_PLACEMENT') return t('unknownPlacement')
  if (code === 'OPTION') return t('noCredentials')
  return t('preflightFailed') + String(code || '')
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

export async function queueRemote(nodes, placement) {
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
    if (!state.regions.length) return original.apply(this, arguments)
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

export function installQueueWrapperWithRetry() {
  if (installQueueWrapper()) return
  let tries = 0
  const poll = setInterval(() => {
    if (installQueueWrapper() || ++tries > 120) clearInterval(poll)
  }, 250)
}
