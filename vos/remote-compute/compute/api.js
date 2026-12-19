import { base } from '../constants.js'
import { t, explain } from './i18n.js'

export async function call(method, path, body) {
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
