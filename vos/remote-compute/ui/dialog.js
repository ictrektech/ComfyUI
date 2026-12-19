import { t } from '../i18n.js'
import { installRemoteStyle } from './styles.js'

export function dialog(title, lines) {
  installRemoteStyle()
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

export function failure(title, message) {
  dialog(title, [String(message)])
}
