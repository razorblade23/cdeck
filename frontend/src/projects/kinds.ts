import type { Project } from './api'
import {
  addEntry,
  canMoveEntry,
  draftsFrom,
  editEntry,
  entriesBody,
  entriesChanged,
  moveEntry,
  removeEntry,
  type NamedDraft,
} from './namedDrafts.ts'

export type KindBody = NonNullable<Project['kinds']>[number]

/** A Kind as Edit project holds it while it is edited. The key stays as its name changes. */
export type KindDraft = NamedDraft

export const draftsFromKinds = (kinds: KindBody[]): KindDraft[] =>
  draftsFrom(kinds).map((draft, place) => ({ ...draft, builtIn: kinds[place].built_in }))

export const kindsBody: (drafts: KindDraft[]) => Pick<KindBody, 'name' | 'description'>[] =
  entriesBody
export const kindsChanged: (drafts: KindDraft[], saved: KindBody[]) => boolean = entriesChanged
export const addKind = (drafts: KindDraft[]): KindDraft[] => addEntry(drafts, 'new-kind')
export const editKind = editEntry
export const removeKind = removeEntry
export const moveKind = moveEntry
export const canMoveKind = canMoveEntry
