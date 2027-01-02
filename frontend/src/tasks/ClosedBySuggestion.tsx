import { closedBy } from '../workflows/suggestion'
import type { Task } from './api'

/** In a Done Task's panel: why accepting a suggestion of Triage's closed it (ADR-0089). */
export function ClosedBySuggestion({
  task,
  onOpen,
}: {
  task: Pick<Task, 'column' | 'suggestion'>
  onOpen: (taskId: number) => void
}) {
  const closed = task.column === 'done' ? closedBy(task.suggestion) : null
  if (!closed) return null
  const { task: other } = closed
  return (
    <p className="closed-by">
      {closed.before}
      {other && (
        <button type="button" className="task-reference" onClick={() => onOpen(other.taskId)}>
          {other.name}
        </button>
      )}
      {closed.after}
    </p>
  )
}
