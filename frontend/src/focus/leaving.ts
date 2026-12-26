/**
 * What the Focus view asks before it takes a Task's details, and the forms in them, off the screen.
 * Each says whether to go on.
 */
import { mayLeave } from '../leaveGuard.ts'

/** Before Show details or Hide details, with the details `open` now. */
export function mayToggleDetails(open: boolean): boolean {
  return !open || mayLeave()
}

/** Before showing `taskId` while `currentId` is shown. */
export function mayShowTask(taskId: number, currentId: number | undefined): boolean {
  return taskId === currentId || mayLeave()
}
