import { freeName, moveItem, nextKey } from './orderedList.ts'

/** An entry of a Project's Kinds or Areas, as the Project API takes it. */
export type NamedEntry = { name: string; description: string }

/**
 * An entry as Edit project holds it while it is edited. The key stays as its name changes. A
 * built-in one keeps its name and its place at the start of the list.
 */
export type NamedDraft = NamedEntry & { key: number; builtIn?: boolean }

export const draftsFrom = (entries: NamedEntry[]): NamedDraft[] =>
  entries.map((entry, key) => ({
    key,
    name: entry.name,
    description: entry.description,
  }))

/**
 * The list as the Project API takes it, the names in lowercase as the backend keeps them. Whether
 * it is valid is the backend's to say.
 */
export const entriesBody = (drafts: NamedDraft[]): NamedEntry[] =>
  drafts.map((entry) => ({
    name: entry.name.trim().toLowerCase(),
    description: entry.description.trim(),
  }))

/** The names a Track of the same form may use: as they will be saved, those still empty left out. */
export const entryNames = (drafts: NamedDraft[]): string[] =>
  entriesBody(drafts)
    .map((entry) => entry.name)
    .filter((name) => name !== '')

/** Whether the list is not what the Project has saved. Only a changed list is sent. */
export function entriesChanged(drafts: NamedDraft[], saved: NamedEntry[]): boolean {
  const before = saved.map(({ name, description }) => ({ name, description }))
  return JSON.stringify(entriesBody(drafts)) !== JSON.stringify(before)
}

/** A new, empty entry at the end. Its name starts as a free one the user is likely to change. */
export function addEntry(drafts: NamedDraft[], base: string): NamedDraft[] {
  const name = freeName(
    base,
    drafts.map((entry) => entry.name),
  )
  return [...drafts, { key: nextKey(drafts), name, description: '' }]
}

/** Changes an entry; of a built-in one only the description. */
export const editEntry = (
  drafts: NamedDraft[],
  key: number,
  change: Partial<NamedEntry>,
): NamedDraft[] =>
  drafts.map((entry) => {
    if (entry.key !== key) return entry
    return { ...entry, ...change, ...(entry.builtIn ? { name: entry.name } : {}) }
  })

export const removeEntry = (drafts: NamedDraft[], key: number): NamedDraft[] =>
  drafts.filter((entry) => entry.key !== key || entry.builtIn)

/** Moves an entry up (-1) or down (1); the same list at either end, or at a built-in one. */
export function moveEntry(drafts: NamedDraft[], key: number, by: -1 | 1): NamedDraft[] {
  const from = drafts.findIndex((entry) => entry.key === key)
  if (drafts[from]?.builtIn || drafts[from + by]?.builtIn) return drafts
  return moveItem(drafts, from, from + by)
}

export const canMoveEntry = (drafts: NamedDraft[], key: number, by: -1 | 1): boolean =>
  moveEntry(drafts, key, by) !== drafts
