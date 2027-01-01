/**
 * The settings of a Step that are about Notes (ADR-0084): `notes` on an Agent or Model step, and
 * `category` and `supersedes` on a Task step.
 */
// The `.ts` extensions let node's test runner load this file.
import { type CategoryOrPlain, isCdecksCategory, NOTE_CATEGORIES } from '../tasks/noteCategory.ts'
import type { Edit, Path } from './yamlEdit.ts'
import { mapping, parseCore, textOr, texts } from './yamlValues.ts'

/**
 * What `notes` can be narrowed to: every Category and plain. Carry-over is left out, as a Step is
 * always given those.
 */
export const FILTERED_CATEGORIES: readonly CategoryOrPlain[] = [
  'plain',
  ...NOTE_CATEGORIES.filter((category) => category !== 'carry-over'),
]

/** What a Task step can make its Note: every Category but cdeck's own. */
export const WRITTEN_CATEGORIES: readonly string[] = NOTE_CATEGORIES.filter(
  (category) => !isCdecksCategory(category),
)

export type NoteSettings = {
  /** The Categories `notes` lists, or null where the Step is given every current Note. */
  notes: string[] | null
  category: string | null
  supersedes: boolean
}

export function readNoteSettings(text: string, path: Path): NoteSettings {
  const file = parseCore(text).toJS({ maxAliasCount: -1 })
  const step = mapping(
    path.reduce<unknown>(
      (node, key) => (node as Record<string, unknown> | null | undefined)?.[String(key)],
      file,
    ),
  )
  return {
    notes: 'notes' in step ? texts(step.notes) : null,
    category: textOr(step.category),
    supersedes: step.supersedes === true,
  }
}

/** Narrow the Notes the Step is given, starting from all of them, or take the setting out. */
export const setNarrowed = (path: Path, narrowed: boolean): Edit =>
  narrowed
    ? { op: 'set', path: [...path, 'notes'], value: [...FILTERED_CATEGORIES] }
    : { op: 'remove', path: [...path, 'notes'] }

/** Give the Step's Note a Category. A plain one supersedes nothing, so `supersedes` goes too. */
export const setCategory = (path: Path, category: string): Edit[] =>
  category
    ? [{ op: 'set', path: [...path, 'category'], value: category }]
    : [
        { op: 'remove', path: [...path, 'supersedes'] },
        { op: 'remove', path: [...path, 'category'] },
      ]

export const setSupersedes = (path: Path, supersedes: boolean): Edit =>
  supersedes
    ? { op: 'set', path: [...path, 'supersedes'], value: true }
    : { op: 'remove', path: [...path, 'supersedes'] }
