/**
 * The words for a Note's Category (ADR-0084). The list is cdeck's own, the same in every Project.
 * Imports nothing, so that anything that shows or offers a Category can use it.
 */

export const NOTE_CATEGORIES = [
  'spec',
  'brief',
  'decision',
  'research',
  'report',
  'triage',
  'continuation',
  'carry-over',
] as const

export type NoteCategory = (typeof NOTE_CATEGORIES)[number]
/** A Category, or `plain`, which is what a Note without one is called where one is named. */
export type CategoryOrPlain = NoteCategory | 'plain'

const NAMES: Record<CategoryOrPlain, string> = {
  spec: 'Spec',
  brief: 'Brief',
  decision: 'Decision',
  research: 'Research',
  report: 'Report',
  triage: 'Triage',
  continuation: 'Continuation',
  'carry-over': 'Carry-over',
  plain: 'Plain',
}

export const categoryName = (category: CategoryOrPlain): string => NAMES[category]

/** Whether only cdeck gives, or takes off, this Category. */
export const isCdecksCategory = (category: CategoryOrPlain): boolean =>
  category === 'continuation' || category === 'carry-over'

/** What you can give a Note: every Category but cdeck's own, and plain, first. */
export const OFFERED_CATEGORIES: readonly CategoryOrPlain[] = [
  'plain',
  ...NOTE_CATEGORIES.filter((category) => !isCdecksCategory(category)),
]
