import { graphData } from '../canvas.js'
import { analyzeGroup, completeGroup } from './model.js'
import { findRegionForSelection, selectionContext } from './regions.js'

export function selectionDetails(canvas) {
  const context = selectionContext(canvas)
  const ids = context.ids
  if (!ids.length) return { context, ids, info: null, analysis: null, completion: null }
  const info = context.groupRegion
    ? { state: 'region', region: context.groupRegion } : findRegionForSelection(ids)
  let analysis = null
  let completion = null
  if (info.state === 'new') {
    const data = graphData()
    analysis = analyzeGroup(ids, data)
    if (!analysis.valid) completion = completeGroup(ids, data)
  }
  return { context, ids, info, analysis, completion }
}
