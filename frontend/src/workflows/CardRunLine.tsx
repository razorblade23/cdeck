import { noDrag } from '../tasks/cardDrag'
import { useRunSummaries } from './api'
import { openRun } from '../navigation'
import { cardRunLine, cardRunLinks } from './runView'

/**
 * What a Card says of its Task's latest Run: the Step's name while it is Queued or Running, a banner
 * where it needs you, and otherwise a quiet "Last Run" line. Opens the Run's page.
 */
export function CardRunLine({
  taskId,
  projectId,
}: {
  taskId: number
  projectId: number
}) {
  const summary = useRunSummaries(projectId).data?.get(taskId)
  const line = cardRunLine(summary)
  if (!line) return null
  return (
    <>
      <button
        {...noDrag}
        type="button"
        className="run-card-line"
        data-tone={line.tone}
        onClick={() => openRun(line.runId)}
      >
        {line.tone === 'active' && <span aria-hidden="true">▶ </span>}
        {line.text}
      </button>
      {cardRunLinks(summary).map((link) => (
        <button
          {...noDrag}
          key={link.text}
          type="button"
          className="run-card-line"
          data-tone="quiet"
          onClick={() => openRun(link.runId)}
        >
          {link.text}
        </button>
      ))}
    </>
  )
}
