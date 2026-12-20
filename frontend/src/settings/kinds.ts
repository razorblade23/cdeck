import type { Kind } from './api'

/** The most a Kind's description may have (the backend's limit, which it enforces). */
export const KIND_DESCRIPTION_MAX = 300

export type KindFields = { name: string; description: string }

export const EMPTY_KIND: KindFields = { name: '', description: '' }

/**
 * The body to add a Kind with, or what is wrong with the fields. The backend checks the name's
 * form and says why it refuses; this only keeps an empty request from being sent.
 */
export function kindAddBody(fields: KindFields): { name: string; description: string } | string {
  const name = fields.name.trim()
  const description = fields.description.trim()
  if (name === '') return 'Give the Kind a name.'
  if (description === '') return 'Describe what the Kind is for, so that Triage can choose it.'
  return { name, description }
}

/** The description to save for a Kind, or what is wrong with it. */
export function kindDescription(description: string): string | { description: string } {
  const trimmed = description.trim()
  if (trimmed === '') return 'Describe what the Kind is for, so that Triage can choose it.'
  return { description: trimmed }
}

/** A built-in Kind keeps its name and can't be removed; its description can change. */
export const canRemoveKind = (kind: Pick<Kind, 'built_in'>): boolean => !kind.built_in
