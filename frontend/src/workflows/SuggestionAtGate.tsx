import { markUnseen } from '../markdown/markdown'
import { openTaskInCdeck } from '../tasks/taskOpening'
import type { SuggestionView } from './suggestion'

/**
 * What Triage suggests, at the Gate cdeck adds for it (ADR-0089): why, each related Task with its
 * Column, and the Assessment and Track the Task gets if it is not closed. All of it is in view, as
 * you judge the suggestion by it. The question itself stands above.
 */
export function SuggestionAtGate({
  suggestion,
  projectId,
}: {
  suggestion: SuggestionView
  projectId: number
}) {
  return (
    <dl className="run-suggestion">
      <dt>Reason, from Triage</dt>
      {/* Text from an Agent, so nothing in it is left unseen. */}
      <dd className="run-gate-message">{markUnseen(suggestion.reason) || 'None given.'}</dd>
      {suggestion.related.length > 0 && (
        <>
          <dt>{suggestion.related.length === 1 ? 'Related Task' : 'Related Tasks'}</dt>
          <dd>
            <ul>
              {suggestion.related.map((task) => (
                <li key={task.taskId}>
                  <button
                    type="button"
                    className="run-suggestion-task"
                    onClick={() => openTaskInCdeck({ projectId, taskId: task.taskId })}
                  >
                    {task.name} {task.title}
                  </button>{' '}
                  <span className="run-suggestion-column muted">in {task.column}</span>
                </li>
              ))}
            </ul>
          </dd>
        </>
      )}
      <dt>Assessment</dt>
      <dd>{suggestion.assessment}</dd>
      <dt>Track it would have</dt>
      <dd>{suggestion.track}</dd>
    </dl>
  )
}
