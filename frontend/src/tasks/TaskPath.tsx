import type { Task } from './api'
import { taskNumber } from './taskNumber'

/**
 * The top of the Task panel: the path of Tasks above the Task, each of which opens in the panel
 * and shows its title in a tooltip, and the Task's own number at the end. For a Task with no
 * parent, only its number. The same in the phone layout, where it wraps.
 */
export function TaskPath({
  task,
  onOpen,
  inert,
}: {
  task: Pick<Task, 'id' | 'number' | 'ancestors'>
  onOpen: (taskId: number) => void
  inert?: boolean
}) {
  return (
    <nav aria-label="Path" className="task-path" inert={inert}>
      {task.ancestors.map(({ id, number, title }) => (
        <span key={id} className="task-path-step">
          <button type="button" className="task-number" title={title} onClick={() => onOpen(id)}>
            {taskNumber(number)}
          </button>
          <span aria-hidden="true">›</span>
        </span>
      ))}
      <span className="task-number">{taskNumber(task.number)}</span>
    </nav>
  )
}
