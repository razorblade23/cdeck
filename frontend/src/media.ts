import { useSyncExternalStore } from 'react'

/**
 * Whether the media `query` matches the window: `matches` says so now, `subscribe` calls `onChange`
 * whenever the answer changes, and the hook `useMatches` renders a component again then.
 */
export function mediaQuery(query: string) {
  const list = window.matchMedia(query)

  function subscribe(onChange: () => void) {
    list.addEventListener('change', onChange)
    return () => list.removeEventListener('change', onChange)
  }
  const matches = () => list.matches
  const useMatches = () => useSyncExternalStore(subscribe, matches)

  return { subscribe, matches, useMatches }
}
