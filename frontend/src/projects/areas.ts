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

export type AreaBody = Project['areas'][number]

/** An Area as Edit project holds it while it is edited. The key stays as its name changes. */
export type AreaDraft = NamedDraft

export const draftsFromAreas: (areas: AreaBody[]) => AreaDraft[] = draftsFrom
export const areasBody: (drafts: AreaDraft[]) => AreaBody[] = entriesBody
export const areasChanged: (drafts: AreaDraft[], saved: AreaBody[]) => boolean = entriesChanged
export const addArea = (drafts: AreaDraft[]): AreaDraft[] => addEntry(drafts, 'new-area')
export const editArea = editEntry
export const removeArea = removeEntry
export const moveArea = moveEntry
export const canMoveArea = canMoveEntry
