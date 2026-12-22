import { useSyncExternalStore } from 'react'

/**
 * The groups of the Workflows tab that you folded (false) or opened (true), by their key. Held
 * outside the tab, so that it outlasts opening a file and leaving the page, and only until a reload.
 */
let choices: ReadonlyMap<string, boolean> = new Map()
const listeners = new Set<() => void>()

function subscribe(onChange: () => void) {
  listeners.add(onChange)
  return () => {
    listeners.delete(onChange)
  }
}

export function chooseGroupOpen(key: string, open: boolean) {
  choices = new Map(choices).set(key, open)
  listeners.forEach((listener) => listener())
}

export const useGroupChoices = () => useSyncExternalStore(subscribe, () => choices)
