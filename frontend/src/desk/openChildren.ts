import { useSyncExternalStore } from 'react'

/**
 * The Parent Runs whose Child Runs the Desk shows, by Run id: none until you expand one. Held
 * outside the Desk, so that it outlasts opening a Run on a phone, and only until a reload.
 */
let open: ReadonlySet<number> = new Set()
const listeners = new Set<() => void>()

function subscribe(onChange: () => void) {
  listeners.add(onChange)
  return () => {
    listeners.delete(onChange)
  }
}

/** Shows the Child Runs of this Parent Run if they are hidden, or else hides them. */
export function toggleChildren(runId: number) {
  const next = new Set(open)
  if (!next.delete(runId)) next.add(runId)
  open = next
  listeners.forEach((listener) => listener())
}

export const useOpenChildren = () => useSyncExternalStore(subscribe, () => open)
