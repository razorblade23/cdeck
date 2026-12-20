import type { Project } from './api'
import { freeName, moveItem, nextKey } from './orderedList.ts'

export type AreaBody = Project['areas'][number]

/** An Area as Edit project holds it while it is edited. The key stays as its name changes. */
export type AreaDraft = { key: number; name: string; description: string }

export const draftsFromAreas = (areas: AreaBody[]): AreaDraft[] =>
  areas.map((area, key) => ({
    key,
    name: area.name,
    description: area.description,
  }))

/** The list as the Project API takes it. Whether it is valid is the backend's to say. */
export const areasBody = (drafts: AreaDraft[]): AreaBody[] =>
  drafts.map((area) => ({
    name: area.name.trim(),
    description: area.description.trim(),
  }))

/** Whether the list is not what the Project has saved. Only a changed list is sent. */
export function areasChanged(drafts: AreaDraft[], saved: AreaBody[]): boolean {
  return JSON.stringify(areasBody(drafts)) !== JSON.stringify(saved)
}

/** A new, empty Area at the end. Its name starts as a free one the user is likely to change. */
export function addArea(drafts: AreaDraft[]): AreaDraft[] {
  const name = freeName(
    'new-area',
    drafts.map((area) => area.name),
  )
  return [...drafts, { key: nextKey(drafts), name, description: '' }]
}

export const editArea = (
  drafts: AreaDraft[],
  key: number,
  change: Partial<Pick<AreaDraft, 'name' | 'description'>>,
): AreaDraft[] => drafts.map((area) => (area.key === key ? { ...area, ...change } : area))

export const removeArea = (drafts: AreaDraft[], key: number): AreaDraft[] =>
  drafts.filter((area) => area.key !== key)

/** Moves an Area up (-1) or down (1); the same list at either end. */
export function moveArea(drafts: AreaDraft[], key: number, by: -1 | 1): AreaDraft[] {
  const from = drafts.findIndex((area) => area.key === key)
  return moveItem(drafts, from, from + by)
}

export const canMoveArea = (drafts: AreaDraft[], key: number, by: -1 | 1): boolean =>
  moveArea(drafts, key, by) !== drafts
