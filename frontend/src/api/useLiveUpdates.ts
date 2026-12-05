import { useQueryClient } from '@tanstack/react-query'
import { useEffect } from 'react'
import { SKILL_LISTING_KEY } from '../settings/api'
import { COMMENTS_KEY } from '../tasks/api'
import { SHEET_KEY } from '../workflows/api'
import { FILE_KEY } from '../workflows/fileApi'

// How long to wait before opening the stream anew after the browser has given up on it.
const REOPEN_MS = 3_000

/**
 * Holds the page's one event stream, and refetches whatever is on screen when the server says
 * something changed. It does so on every connection too, as changes may have been missed while
 * there was none. Comments, listings of skills, the text a Dispatch sheet shows and the
 * Workflow file being edited are the exceptions: they are not read again unless the user asks.
 */
export function useLiveUpdates() {
  const queryClient = useQueryClient()
  useEffect(() => {
    let source: EventSource
    let reopening: number | undefined
    // The message carries no data, so every query of what cdeck stores may be out of date.
    const refetch = () =>
      void queryClient.invalidateQueries({
        predicate: ({ queryKey }) =>
          queryKey[0] !== COMMENTS_KEY &&
          queryKey[0] !== SKILL_LISTING_KEY &&
          queryKey[0] !== SHEET_KEY &&
          queryKey[0] !== FILE_KEY,
      })

    function open() {
      source = new EventSource('/api/events')
      source.onopen = refetch
      source.onmessage = refetch
      source.onerror = () => {
        // The browser reconnects a lost connection by itself, but gives up for good on an answer
        // that is no event stream, as a proxy gives while cdeck restarts.
        if (source.readyState === EventSource.CLOSED) {
          reopening = window.setTimeout(open, REOPEN_MS)
        }
      }
    }

    open()
    return () => {
      window.clearTimeout(reopening)
      source.close()
    }
  }, [queryClient])
}
