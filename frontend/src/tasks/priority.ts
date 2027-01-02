/**
 * The levels of Priority (ADR-0087), which the API gives as these words, highest first, and what the
 * Task panel and a Card say of a Task's Priority.
 */

// The `.ts` extension lets node's test runner load this file.
import type { components } from '../api/schema'
import { taskNumber } from './taskNumber.ts'

export type Priority = components['schemas']['Priority']

/** Each level as it is written: always a word, never colour alone. */
export const PRIORITY_WORDS: Record<Priority, string> = {
  urgent: 'Urgent',
  high: 'High',
  normal: 'Normal',
  low: 'Low',
}

export const PRIORITIES = Object.keys(PRIORITY_WORDS) as Priority[]

export const DEFAULT_PRIORITY: Priority = 'normal'

/** What of a Task's read says what its Priority is and where it comes from. */
export type PriorityOfTask = Pick<
  components['schemas']['TaskRead'],
  'priority' | 'priority_source' | 'own_priority' | 'priority_parent_number' | 'track'
> &
  Partial<Pick<components['schemas']['TaskRead'], 'parent_id' | 'has_unfinished_run'>>

/** A level where nothing beside it says that it is a Priority, as "High priority". */
export function levelWords(level: Priority): string {
  return `${PRIORITY_WORDS[level]} priority`
}

/** The Priority in force and its source, as "High, from Track bug". */
export function priorityText(task: PriorityOfTask): string {
  const level = PRIORITY_WORDS[task.priority]
  switch (task.priority_source) {
    case 'task':
      return `${level}, set by you`
    case 'track':
      return `${level}, from Track ${task.track}`
    case 'parent': {
      const number = task.priority_parent_number
      return `${level}, from the Parent Run${number == null ? '' : ` of ${taskNumber(number)}`}`
    }
    case 'default':
      return `${level}, as the Task is untriaged`
  }
}

/** The Task's Track, for where `priorityText` doesn't name it; null where there is nothing to add. */
export function trackLine(task: PriorityOfTask): string | null {
  // `default` says that the Task is untriaged, and so has no Track.
  if (task.priority_source === 'track' || task.priority_source === 'default') return null
  return `Track: ${task.track ?? 'untriaged'}`
}

/** What a Card says: the level set on the Task itself, and nothing otherwise. */
export function cardPriority(task: Pick<PriorityOfTask, 'own_priority'>): string | null {
  return task.own_priority === null ? null : levelWords(task.own_priority)
}

export type PriorityChoice = {
  /** What is sent: a level, or null to set none on the Task. */
  value: Priority | null
  label: string
  chosen: boolean
}

/** The choices of the Task panel's control: none of its own first, then the levels. */
export function priorityChoices(task: PriorityOfTask): PriorityChoice[] {
  return [null, ...PRIORITIES].map((value) => ({
    value,
    label: value === null ? goingBack(task) : PRIORITY_WORDS[value],
    chosen: task.own_priority === value,
  }))
}

/** The choice of no Priority of its own, named by where the Task's then comes from. */
function goingBack(task: PriorityOfTask): string {
  if (task.priority_source === 'parent') return 'From the Parent Run'
  // With a Priority set on it, a Child Task's read doesn't say whether its Run is a Child Run.
  const mayBeChildRun =
    task.own_priority !== null && task.parent_id != null && task.has_unfinished_run
  return task.track === null || mayBeChildRun ? 'None of its own' : `From Track ${task.track}`
}
