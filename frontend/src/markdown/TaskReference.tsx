import { useTask } from '../tasks/api'
import { taskNumber } from '../tasks/taskNumber'
import { openTaskInCdeck } from '../tasks/taskOpening'

/**
 * A `T-42` in rendered text: a button, set as a link, that opens the Task in cdeck, once it is known to exist. While
 * that is not known, and when there is no such Task, it is the plain text.
 */
export function TaskReference({ number }: { number: number }) {
  const task = useTask(number)
  const text = taskNumber(number)
  if (!task.data) return <>{text}</>
  const { project_id: projectId } = task.data
  return (
    <button
      type="button"
      className="task-reference"
      title={task.data.title}
      onClick={() => openTaskInCdeck({ projectId, taskId: number })}
    >
      {text}
    </button>
  )
}
