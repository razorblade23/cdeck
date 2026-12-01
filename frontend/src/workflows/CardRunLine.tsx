import { noDrag } from '../tasks/cardDrag'
import { useRunSummaries } from './api'
import { openRunDrawer } from './overlays'
import { cardRunLine } from './runView'

/**
 * What a Card says of its Task's latest Run: the Step's name while it is Queued or Running, a banner
 * where it needs you, and otherwise a quiet "Last Run" line. Opens the Run's drawer.
 */
export function CardRunLine({ taskId, projectId }: { taskId: number; projectId: number }) {
  const line = cardRunLine(useRunSummaries(projectId).data?.get(taskId))
  if (!line) return null
  return (
    <button
      {...noDrag}
      type="button"
      className="run-card-line"
      data-tone={line.tone}
      onClick={() => openRunDrawer(line.runId)}
    >
      {line.tone === 'active' && <span aria-hidden="true">▶ </span>}
      {line.text}
    </button>
  )
}
