/**
 * What was typed on a Run's page and not sent, kept while its address is open. The phone layout and
 * the wider ones show the page in different places of the app, so a resize between them mounts it
 * anew: what is typed is held here, and not only in the page.
 */
import { useState, useSyncExternalStore } from 'react'

const drafts = new Map<number, Map<string, unknown>>()
const listeners = new Set<() => void>()

const changed = () => listeners.forEach((listener) => listener())

/** Hear of every change to what is kept. Returns what stops that. */
export function subscribeRunDrafts(listener: () => void) {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

/** What is kept under `name` for the Run, or undefined where nothing is. */
export const runDraft = (runId: number, name: string): unknown => drafts.get(runId)?.get(name)

/** Keep `value` under `name` for the Run. */
export function keepRunDraft(runId: number, name: string, value: unknown) {
  const ofRun = drafts.get(runId) ?? new Map<string, unknown>()
  drafts.set(runId, ofRun.set(name, value))
  changed()
}

/** Drop all that is kept for the Run, as when its page is left. */
export function forgetRunDrafts(runId: number) {
  drafts.delete(runId)
  changed()
}

/** The name of the draft of the Steering message to an Attempt. */
export const steerDraftName = (attemptId: number) => `steer:${attemptId}`

/**
 * What is left of `draft` once `sent`, which was its trimmed text, has been accepted: what was
 * typed after it. A draft edited in any other way stays whole, as nothing typed may be lost.
 */
export function withoutSent(draft: string, sent: string): string {
  if (draft.trim() === sent) return ''
  const start = draft.trimStart()
  const after = start.slice(sent.length)
  return start.startsWith(sent) && /^\s/.test(after) ? after.trimStart() : draft
}

/** Take `sent` out of the draft kept under `name`. Where none is kept, none is created. */
export function clearSent(runId: number, name: string, sent: string) {
  const kept = runDraft(runId, name)
  if (typeof kept === 'string') keepRunDraft(runId, name, withoutSent(kept, sent))
}

/**
 * State of a Run's page that a resize doesn't lose, and that shows a change made outside the page.
 * `initial` counts as it is when the component is mounted.
 */
export function useRunDraft<T>(runId: number, name: string, initial: T): [T, (value: T) => void] {
  // Held, as what is read must be the same value until something changes.
  const [first] = useState(initial)
  const value = useSyncExternalStore(
    subscribeRunDrafts,
    () => (runDraft(runId, name) as T | undefined) ?? first,
  )
  return [value, (next) => keepRunDraft(runId, name, next)]
}
