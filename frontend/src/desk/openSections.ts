import { useSyncExternalStore } from 'react'

/** The sections of the Desk, which fold from their headings. */
export type SectionId = 'needs-you' | 'in-progress' | 'queued' | 'to-review' | 'intake'

/**
 * The sections that are folded: Queued until you open it. Held outside the Desk, so that it
 * outlasts opening a Run on a phone, and only until a reload.
 */
let folded: ReadonlySet<SectionId> = new Set<SectionId>(['queued'])
const listeners = new Set<() => void>()

function subscribe(onChange: () => void) {
  listeners.add(onChange)
  return () => {
    listeners.delete(onChange)
  }
}

/** Folds this section if it is open, or else opens it. */
export function toggleSection(id: SectionId) {
  const next = new Set(folded)
  if (!next.delete(id)) next.add(id)
  folded = next
  listeners.forEach((listener) => listener())
}

export const useFoldedSections = () => useSyncExternalStore(subscribe, () => folded)
