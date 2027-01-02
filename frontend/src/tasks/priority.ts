/** The levels of Priority (ADR-0087), which the API gives as these words, highest first. */

// The `.ts` extension lets node's test runner load this file.
import type { components } from '../api/schema'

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
