import type { ColumnName, Task } from './api'
import { COLUMN_NAMES } from './columns.ts'

/**
 * The Columns the Task panel's **Move** offers a Task. The server refuses to put a Child Task in
 * Next or Later unless it is in Now or Done, where it is not Open, so Next is not offered to an
 * Open Child Task. Its own Column is offered, and shown as the one it is in.
 */
export function movableColumns(task: Pick<Task, 'column' | 'parent_id'>): ColumnName[] {
  const open = task.parent_id != null && task.column !== 'now' && task.column !== 'done'
  return COLUMN_NAMES.filter((name) => !(open && name === 'next'))
}
