import { taskNumber } from './taskNumber'

/** The number shown beside a Task's title, in every layout. */
export function TaskNumber({ taskId }: { taskId: number }) {
  return <small className="task-number">{taskNumber(taskId)}</small>
}
