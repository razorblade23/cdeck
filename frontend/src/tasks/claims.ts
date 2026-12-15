import type { Task } from './api'
import { taskNumber } from './taskNumber.ts'

type Claim = NonNullable<Task['claim']>

/** `T-5 Fix login`, or just `T-5` once that Task is gone: whose Session holds a Claim. */
export function claimHolder(claim: Pick<Claim, 'holder_task_id' | 'holder_title'>): string {
  const number = taskNumber(claim.holder_task_id)
  return claim.holder_title ? `${number} ${claim.holder_title}` : number
}

/** What a Card or the panel says of a Task's Claim, or null when it has none. */
export function claimLine(task: Pick<Task, 'claim'>): string | null {
  return task.claim ? `Claimed by the Session on ${claimHolder(task.claim)}` : null
}
