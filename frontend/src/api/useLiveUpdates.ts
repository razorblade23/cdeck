import { useQueryClient } from '@tanstack/react-query'
import { useEffect } from 'react'
import { SKILL_LISTING_KEY } from '../settings/api'
import { COMMENTS_KEY } from '../tasks/api'
import { SHEET_KEY } from '../workflows/api'
import { MERGE_ASSESSMENT_KEY } from '../tasks/pullRequest'
import { readOnChange } from './liveQueries'
import { liveReads } from './liveReads'

// How long to wait before opening the stream anew after the browser has given up on it.
const REOPEN_MS = 3_000

/**
 * Holds the page's one event stream, and refetches whatever is on screen when the server says
 * something changed, as `liveReads` times it. It does so on every connection too, as changes may
 * have been missed while there was none. Comments, listings of skills, the text a Dispatch sheet
 * shows and the Workflow file being edited are the exceptions: they are not read again unless the
 * user asks. Nor is what the Merge dialog shows, which asks GitHub and is read again at the slow
 * poll.
 */
export function useLiveUpdates() {
  const queryClient = useQueryClient()
  useEffect(() => {
    let source: EventSource
    let reopening: number | undefined
    // The message carries no data, so every query of what cdeck stores may be out of date.
    const live = liveReads(queryClient, (queryKey) =>
      readOnChange(queryKey, [
        COMMENTS_KEY,
        SKILL_LISTING_KEY,
        SHEET_KEY,
        MERGE_ASSESSMENT_KEY,
      ]),
    )

    function open() {
      source = new EventSource('/api/events')
      source.onopen = live.connected
      source.onmessage = live.changed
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
      live.stop()
    }
  }, [queryClient])
}
