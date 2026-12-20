import { base } from './constants.js'

export async function fetchPlacements() {
  try {
    const response = await fetch(base + 'compute/selection/placements', { cache: 'no-store' })
    if (response.ok) {
      const rows = await response.json()
      if (Array.isArray(rows)) return rows
    }
  } catch (ignored) {
    // Keep the last list; the menu shows no deployments until a refresh works.
  }
  return null
}

export async function preflight(inner, placement, typed) {
  const response = await fetch(base + 'compute/preflight', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ deployment: placement.deployment_id, graph: inner, typed: !!typed })
  })
  let body = {}
  try { body = await response.json() } catch (ignored) { body = {} }
  if (!response.ok) return { ok: false, code: body.code || response.status }
  return body
}
