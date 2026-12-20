import { t, explain } from './i18n.js'
import { call } from './api.js'
import { buildView } from './view.js'

export function buildPanel() {
  const view = buildView()
  let follow

  const run = (action) => action().then(load).catch((exc) => { view.error.textContent = exc.message })

  // A deployment the control plane is still working on becomes running or stopped seconds later.
  function followChanges(items) {
    clearTimeout(follow)
    const changing = items.some((item) => item.weight_reconfiguring
      || ['pending', 'stopping', 'deleting'].includes(item.state))
    if (!changing) return
    follow = setTimeout(() => {
      if (!view.shell.isConnected) return
      loadRows().catch((exc) => { view.error.textContent = exc.message })
    }, 5000)
  }

  async function loadRows() {
    const data = await call('GET', 'compute/nodes')
    view.drawNodes(data.nodes || [], (node) => run(() => call(
      'POST', 'compute/deployments', { kind: node.kind, node_id: node.id })))
    const deployments = data.deployments || []
    followChanges(deployments)
    view.drawDeployments(deployments, (action, item) => {
      if (action === 'remove' && !window.confirm(t('confirmRemove'))) return
      const path = action === 'remove'
        ? 'compute/deployments/' + item.id
        : 'compute/deployments/' + item.id + '/' + action
      run(() => call(action === 'remove' ? 'DELETE' : 'POST', path))
    })
  }

  async function load() {
    view.error.textContent = ''
    view.credentialError.textContent = ''
    view.credentialOk.textContent = ''
    view.setStatus(t('loading'), 'loading')
    let state
    try {
      state = await call('GET', 'compute/credential')
    } catch (exc) {
      view.setStatus('')
      view.credentialInfo.textContent = exc.message
      return
    }
    view.showCredential(state)
    if (!state.configured) {
      view.nodesList.replaceChildren()
      view.deploymentsList.replaceChildren()
      view.setStatus(t('missing'), 'warn')
      return
    }
    try {
      await loadRows()
      view.setStatus(t('ready'), 'ok')
    } catch (exc) {
      view.setStatus('')
      view.error.textContent = exc.message
    }
  }

  view.saveButton.onclick = async () => {
    view.credentialError.textContent = ''
    view.credentialOk.textContent = t('saving')
    try {
      const saved = await call('PUT', 'compute/credential',
        { url: view.urlInput.value.trim(), token: view.tokenInput.value.trim() })
      view.showCredential(saved)
      view.credentialOk.textContent = t('saved')
    } catch (exc) {
      view.credentialOk.textContent = ''
      view.credentialError.textContent = exc.message
      return
    }
    try {
      await loadRows()
      view.setStatus(t('ready'), 'ok')
    } catch (ignored) {
      view.setStatus('')
    }
  }

  view.testButton.onclick = async () => {
    view.credentialError.textContent = ''
    view.credentialOk.textContent = t('testing')
    try {
      const result = await call('POST', 'compute/credential/test')
      if (!result.ok) throw new Error(explain(result.code))
      view.credentialOk.textContent = t('connected', { count: result.targets })
    } catch (exc) {
      view.credentialOk.textContent = ''
      view.credentialError.textContent = exc.message
      return
    }
    try {
      await loadRows()
      view.setStatus(t('ready'), 'ok')
    } catch (ignored) {
      view.setStatus('')
    }
  }

  view.refresh.onclick = load
  return { element: view.element, load, showTab: view.showTab, getActiveTab: view.getActiveTab }
}
