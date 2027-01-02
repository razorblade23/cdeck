import type { Project } from './api'
import { DEFAULT_PRIORITY, type Priority } from '../tasks/priority.ts'
import { freeName, moveItem, nextKey } from './orderedList.ts'

export type TrackBody = Project['tracks'][number]

/** The Efforts, in their fixed order. */
export const EFFORTS = ['trivial', 'small', 'large']

/** The names a Project's own Tracks may not have: those of the two fixed ones. */
export const FIXED_FIRST_NAME = 'human'
export const CATCH_ALL_NAME = 'default'

/**
 * A Track as Edit project holds it while the list is edited. The key stays as the name changes.
 * A part with nothing in it matches anything; the Workflow is '' while none is picked.
 */
export type RuleDraft = {
  key: number
  name: string
  kinds: string[]
  efforts: string[]
  areas: string[]
  workflow: string
  startWhenTakenOn: boolean
  mergeWithoutYou: boolean
  /** The fixed first rule has none: its Normal here is never shown or sent. */
  priority: Priority
}

/** What a place of the list is: the fixed first rule, the catch-all last, or one of your own. */
export type RulePart = 'first' | 'catch-all' | 'own'

export function partAt(place: number, length: number): RulePart {
  if (place === 0) return 'first'
  if (place === length - 1) return 'catch-all'
  return 'own'
}

export const draftsFromTracks = (tracks: TrackBody[]): RuleDraft[] =>
  tracks.map((rule, key) => ({
    key,
    name: rule.name,
    kinds: rule.kinds ?? [],
    efforts: rule.efforts ?? [],
    areas: rule.areas ?? [],
    workflow: rule.workflow,
    startWhenTakenOn: rule.start_when_taken_on,
    mergeWithoutYou: rule.merge_without_you,
    priority: rule.priority ?? DEFAULT_PRIORITY,
  }))

const orNull = (values: string[]): string[] | null => (values.length === 0 ? null : values)

/** The list as the Project API takes it: a part with nothing in it is left out, not empty. */
export const tracksBody = (drafts: RuleDraft[]): TrackBody[] =>
  drafts.map((rule, place) => ({
    name: rule.name.trim(),
    workflow: rule.workflow,
    kinds: orNull(rule.kinds),
    efforts: orNull(rule.efforts),
    areas: orNull(rule.areas),
    // A `human` Workflow runs nothing. The form keeps the ticks in case you pick another again.
    start_when_taken_on: rule.workflow !== 'human' && rule.startWhenTakenOn,
    merge_without_you: rule.workflow !== 'human' && rule.mergeWithoutYou,
    priority: place === 0 ? null : rule.priority,
  }))

/**
 * What Edit project says above the rules about May merge without you: that it counts only while
 * the Project's switch is on, or that no Run will merge while no Track is ticked.
 */
export function mergeNote(
  drafts: RuleDraft[],
  switchOn: boolean,
): { warning: boolean; text: string } | null {
  if (!switchOn) {
    const text =
      'May merge without you counts only while Let Runs merge without you is on, under Merging.'
    return { warning: false, text }
  }
  if (tracksBody(drafts).some((rule) => rule.merge_without_you)) return null
  const text = 'No Run will merge without you: no Track says May merge without you.'
  return { warning: true, text }
}

/** A saved rule in the same shape {@link tracksBody} gives, so the two can be compared. */
const normalised = (rule: TrackBody, place: number): TrackBody => ({
  name: rule.name,
  workflow: rule.workflow,
  kinds: rule.kinds ?? null,
  efforts: rule.efforts ?? null,
  areas: rule.areas ?? null,
  start_when_taken_on: rule.start_when_taken_on,
  merge_without_you: rule.merge_without_you,
  priority: place === 0 ? null : (rule.priority ?? DEFAULT_PRIORITY),
})

/** Whether the list is not what the Project has saved. Only a changed list is sent. */
export function tracksChanged(drafts: RuleDraft[], saved: TrackBody[]): boolean {
  return JSON.stringify(tracksBody(drafts)) !== JSON.stringify(saved.map(normalised))
}

/** Where a rule may be moved to: not above the first rule or below the catch-all. */
export function canMoveRule(drafts: RuleDraft[], key: number, by: -1 | 1): boolean {
  const place = drafts.findIndex((rule) => rule.key === key)
  if (place < 0 || partAt(place, drafts.length) !== 'own') return false
  return partAt(place + by, drafts.length) === 'own'
}

/** Moves one of your own rules up (-1) or down (1); the same list where it can't move. */
export function moveRule(drafts: RuleDraft[], key: number, by: -1 | 1): RuleDraft[] {
  if (!canMoveRule(drafts, key, by)) return drafts
  const place = drafts.findIndex((rule) => rule.key === key)
  return moveItem(drafts, place, place + by)
}

/** A new rule of your own, with no condition and no Workflow yet, just above the catch-all. */
export function addRule(drafts: RuleDraft[]): RuleDraft[] {
  const name = freeName(
    'new-track',
    drafts.map((rule) => rule.name),
  )
  const added: RuleDraft = {
    key: nextKey(drafts),
    name,
    kinds: [],
    efforts: [],
    areas: [],
    workflow: '',
    startWhenTakenOn: false,
    mergeWithoutYou: false,
    priority: DEFAULT_PRIORITY,
  }
  return [...drafts.slice(0, -1), added, ...drafts.slice(-1)]
}

/** Removes one of your own rules; the two fixed ones stay. */
export function removeRule(drafts: RuleDraft[], key: number): RuleDraft[] {
  const place = drafts.findIndex((rule) => rule.key === key)
  return partAt(place, drafts.length) === 'own' ? drafts.filter((rule) => rule.key !== key) : drafts
}

/**
 * Changes a rule. The first rule can't change at all, and the catch-all only in its Workflow, its
 * Priority, whether it starts when taken on and whether it may merge without you.
 */
export function editRule(
  drafts: RuleDraft[],
  key: number,
  change: Partial<Omit<RuleDraft, 'key'>>,
): RuleDraft[] {
  const place = drafts.findIndex((rule) => rule.key === key)
  const part = partAt(place, drafts.length)
  if (part === 'first') return drafts
  const allowed =
    part === 'catch-all'
      ? {
          workflow: change.workflow,
          startWhenTakenOn: change.startWhenTakenOn,
          mergeWithoutYou: change.mergeWithoutYou,
          priority: change.priority,
        }
      : change
  const next = Object.fromEntries(Object.entries(allowed).filter(([, v]) => v !== undefined))
  return drafts.map((rule) => (rule.key === key ? { ...rule, ...next } : rule))
}

/** Adds the value to the list, or removes it if it is there. Efforts stay in their fixed order. */
export function toggled(values: string[], value: string, order?: string[]): string[] {
  if (values.includes(value)) return values.filter((v) => v !== value)
  const next = [...values, value]
  return order ? order.filter((v) => next.includes(v)) : next
}

/**
 * What a rule says, in a few words, for the folded line: its Kinds, Efforts and Areas, or
 * "everything else" with no condition.
 */
export function ruleText(rule: Pick<RuleDraft, 'kinds' | 'efforts' | 'areas'>): string {
  const parts = [
    rule.kinds.length > 0 && `Kind ${rule.kinds.join(' or ')}`,
    rule.efforts.length > 0 && `Effort ${rule.efforts.join(' or ')}`,
    rule.areas.length > 0 && `Area ${rule.areas.join(' or ')}`,
  ].filter(Boolean)
  return parts.length === 0 ? 'everything else' : parts.join(', ')
}

/**
 * The choices of a part: what exists, then what the rule names that no longer does, so that a
 * value the list names can always be seen and unticked.
 */
export function choicesWith(existing: string[], selected: string[]): string[] {
  return [...existing, ...selected.filter((value) => !existing.includes(value))]
}

/**
 * The warnings of the saved list, with the names of the two rules in them, as the Project API
 * gives them. They are only shown: the routing module works them out.
 */
export function neverMatchLines(
  saved: TrackBody[],
  found: { place: number; caught_by: number }[],
): { place: number; text: string }[] {
  return found.flatMap((one) => {
    const rule = saved[one.place]
    const above = saved[one.caught_by]
    if (!rule || !above) return []
    return [
      {
        place: one.place,
        text: `The ${rule.name} Track can never match: the ${above.name} Track above it matches all it would.`,
      },
    ]
  })
}
