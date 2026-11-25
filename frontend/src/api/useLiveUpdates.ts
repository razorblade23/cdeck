import { useQueryClient } from '@tanstack/react-query'
import { useEffect } from 'react'

// How long to wait before opening the stream anew after the browser has given up on it.
const REOPEN_MS = 3_000

/**
 * Holds the page's one event stream, and refetches whatever is on screen when the server says
 * something changed. It does so on every connection too, as changes may have been missed while
 * there was none.
 */
export function useLiveUpdates() {
  const queryClient = useQueryClient()
  useEffect(() => {
    let source: EventSource
    let reopening: number | undefined
    // The message carries no data, so every query may be out of date.
    const refetch = () => void queryClient.invalidateQueries()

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
