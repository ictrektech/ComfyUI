import { t } from './i18n.js'
import { sidebarTabStore } from './tabs.js'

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

export function buildView() {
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

  function drawNodes(nodes, onDeploy) {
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
      const deploy = makeButton('primary', 'play', t('deploy'), () => onDeploy(node))
      item.append(main, deploy)
      nodesList.append(item)
    }
  }

  function drawDeployments(items, onAction) {
    deploymentsList.replaceChildren()
    deployments.label.textContent = `${t('deployments')} (${items.length})`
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
        actions.append(makeButton(className, icon, label, () => onAction(action, item)))
      }
      if (item.state === 'running' || item.state === 'pending') change('stop', 'square', t('stop'), 'danger')
      if (item.state === 'stopped' || item.state === 'failed') change('start', 'play', t('start'), 'primary')
      actions.append(makeButton('danger', 'trash-2', t('remove'), () => onAction('remove', item)))
      card.append(actions)
      deploymentsList.append(card)
    }
  }

  return {
    element: shell, shell, status, error, credentialInfo, urlInput, tokenInput,
    credentialError, credentialOk, saveButton, testButton, refresh, nodesList, deploymentsList,
    setStatus, showCredential, drawNodes, drawDeployments, showTab, getActiveTab: () => activeTab
  }
}
