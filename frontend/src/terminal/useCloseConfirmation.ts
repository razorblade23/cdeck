import { useEffect } from 'react'

/**
 * While `active`, have the browser ask before the page is closed or reloaded, such as by a
 * Ctrl+W meant for Claude Code. Browsers ask only once the user has interacted with the page,
 * and word the question themselves.
 */
export function useCloseConfirmation(active: boolean) {
  useEffect(() => {
    if (!active) return
    const ask = (event: BeforeUnloadEvent) => event.preventDefault()
    window.addEventListener('beforeunload', ask)
    return () => window.removeEventListener('beforeunload', ask)
  }, [active])
}
