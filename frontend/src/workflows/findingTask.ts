import { taskNumber } from '../tasks/taskNumber.ts'
import type { Finding } from './findings'

/** The Task of a deferred finding as its row names it: the words before it, and which Task. */
export type FindingTaskLink = { words: string; name: string; taskId: number }

/** The Task made of the finding, or the one that already covered it; null where there is none. */
export function findingTaskLink(finding: Finding): FindingTaskLink | null {
  const task = finding.task
  if (finding.state !== 'deferred' || !task) return null
  return {
    words: task.covers ? 'Covered by' : 'Task',
    name: taskNumber(task.number),
    taskId: task.id,
  }
}
