import { noDrag } from '../tasks/cardDrag'
import { Icon } from '../icons'
import { useRunSummaries } from './api'
import { openRun } from '../navigation'
import { cardRunLine, cardRunLinks } from './runSummary'
import type { Suggestion } from './suggestion'

/**
 * What a Card says of its Task's latest Run, as one quiet row: an icon, the state in words, the
 * Step and why it waits, and a chevron that says it opens the Run's page. Only a Run that needs you
 * (At a Gate, Asking, Failed) is tinted. It stands under the title or in the controls row.
 */
export function CardRunLine({
  taskId,
  projectId,
  suggestion,
}: {
  taskId: number
  projectId: number
  suggestion?: Suggestion | null
}) {
  const summary = useRunSummaries(projectId).data?.get(taskId)
  const line = cardRunLine(summary, suggestion)
  if (!line) return null
  return (
    <button
      {...noDrag}
      type="button"
      className="run-card-line"
      data-tone={line.tone}
      onClick={() => openRun(line.runId)}
    >
      {line.icon && <Icon name={line.icon} className="run-card-icon" />}
      <span className="run-card-text">
        <span className="run-card-state">{line.state}</span>
        {line.detail && ` · ${line.detail}`}
      </span>
      <Icon name="chevronRight" className="run-card-open" />
    </button>
  )
}

/** Under a Card's title, a row for each link from its Task's latest Run to a related Run. */
export function CardRunLinks({
  taskId,
  projectId,
}: {
  taskId: number
  projectId: number
}) {
  const summary = useRunSummaries(projectId).data?.get(taskId)
  return (
    <>
      {cardRunLinks(summary).map((link) => (
        <button
          {...noDrag}
          key={link.text}
          type="button"
          className="run-card-line"
          data-tone="quiet"
          onClick={() => openRun(link.runId)}
        >
          <span className="run-card-text">{link.text}</span>
          <Icon name="chevronRight" className="run-card-open" />
        </button>
      ))}
    </>
  )
}
