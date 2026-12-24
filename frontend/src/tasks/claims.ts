import type { Task } from './api'
import { namedTask } from './taskNumber.ts'

type Claim = NonNullable<Task['claim']>

/** `T-5 Fix login`: whose Session holds a Claim. */
export function claimHolder(claim: Pick<Claim, 'holder_task_number' | 'holder_title'>): string {
  return namedTask(claim.holder_task_number, claim.holder_title)
}

/** What a Card or the panel says of a Task's Claim, or null when it has none. */
export function claimLine(task: Pick<Task, 'claim'>): string | null {
  return task.claim ? `Claimed by the Session on ${claimHolder(task.claim)}` : null
}
