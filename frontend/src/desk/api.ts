import { useQuery } from '@tanstack/react-query'
import { apiGet } from '../api/client'
import type { NeedsYouItem } from './deskView'

/**
 * The Desk: what needs you in any Project. Read again whenever the server says something
 * changed, as when a Run is Answered, Retried, Accepted or Cancelled, or a Session changes state.
 */
export function useDesk() {
  return useQuery({
    queryKey: ['desk'],
    queryFn: () => apiGet<{ needs_you: NeedsYouItem[] }>('/desk'),
  })
}
