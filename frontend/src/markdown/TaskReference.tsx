import { useContext } from 'react'
import { useTaskByNumber } from '../tasks/api'
import { taskNumber } from '../tasks/taskNumber'
import { openTaskInCdeck } from '../tasks/taskOpening'
import { TextProject } from './textProject'

/**
 * A `T-42` in rendered text: a button, set as a link, that opens that Project's Task with number 42
 * in cdeck, once it is known to exist. While that is not known, and when the Project has no such
 * number, it is the plain text.
 */
export function TaskReference({ number }: { number: number }) {
  const task = useTaskByNumber(useContext(TextProject), number)
  const text = taskNumber(number)
  if (!task.data) return <>{text}</>
  const { id: taskId, project_id: projectId, title } = task.data
  return (
    <button
      type="button"
      className="task-reference"
      title={title}
      onClick={() => openTaskInCdeck({ projectId, taskId })}
    >
      {text}
    </button>
  )
}
