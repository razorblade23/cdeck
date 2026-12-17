import { useState } from 'react'
import type { HandoffNote } from './api'

/** A Handoff note being edited: the text so far, and the note it was begun or last saved from. */
export type NoteDraft = { text: string; from: HandoffNote | null }

/** Whether the draft says something else than the note it was begun from. */
export const isDraftChanged = (draft: NoteDraft) =>
  draft.text.trim() !== (draft.from?.text ?? '').trim()

/** The drafts of Handoff notes, by Task id. */
export type NoteDrafts = {
  get: (taskId: number) => NoteDraft | undefined
  /** Keep the draft, or discard it with undefined. */
  set: (taskId: number, draft: NoteDraft | undefined) => void
  subscribe: (onChange: () => void) => () => void
}

function createNoteDrafts(): NoteDrafts {
  const drafts = new Map<number, NoteDraft>()
  const listeners = new Set<() => void>()
  return {
    get: (taskId) => drafts.get(taskId),
    set: (taskId, draft) => {
      if (draft) drafts.set(taskId, draft)
      else drafts.delete(taskId)
      listeners.forEach((listener) => listener())
    },
    subscribe: (onChange) => {
      listeners.add(onChange)
      return () => listeners.delete(onChange)
    },
  }
}

/**
 * Drafts that last as long as the caller, so that one outlives whatever shows it: it comes back
 * with its Task.
 */
export function useNoteDrafts(): NoteDrafts {
  const [drafts] = useState(createNoteDrafts)
  return drafts
}
