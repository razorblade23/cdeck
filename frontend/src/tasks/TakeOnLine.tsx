import type { Task } from './api'
import { takeOnLine } from './intake'

/** Where the Take on of a Task in Intake stands, on its Card and above its buttons. */
export function TakeOnLine({ task }: { task: Pick<Task, 'take_on'> }) {
  const line = takeOnLine(task)
  if (!line) return null
  return (
    <span
      role={line.waiting ? 'status' : 'alert'}
      className={line.waiting ? 'card-status loading-line' : 'card-status'}
    >
      {line.text}
    </span>
  )
}
