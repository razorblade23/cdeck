/**
 * What was typed on a Run's page and not sent, kept while its address is open. The phone layout and
 * the wider ones show the page in different places of the app, so a resize between them mounts it
 * anew: what is typed is held here, and not only in the page.
 */
import { useState } from 'react'

const drafts = new Map<number, Map<string, unknown>>()

/** What is kept under `name` for the Run, or undefined where nothing is. */
export const runDraft = (runId: number, name: string): unknown => drafts.get(runId)?.get(name)

/** Keep `value` under `name` for the Run. */
export function keepRunDraft(runId: number, name: string, value: unknown) {
  const ofRun = drafts.get(runId) ?? new Map<string, unknown>()
  drafts.set(runId, ofRun.set(name, value))
}

/** Drop all that is kept for the Run, as when its page is left. */
export function forgetRunDrafts(runId: number) {
  drafts.delete(runId)
}

/**
 * State of a Run's page that a resize doesn't lose. The `name` must stay the same for as long as
 * the component is mounted: give one that changes a `key`.
 */
export function useRunDraft<T>(runId: number, name: string, initial: T): [T, (value: T) => void] {
  const [value, setValue] = useState<T>(() => (runDraft(runId, name) as T | undefined) ?? initial)
  return [
    value,
    (next) => {
      keepRunDraft(runId, name, next)
      setValue(next)
    },
  ]
}
