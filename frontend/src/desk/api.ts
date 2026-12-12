import { useQuery } from '@tanstack/react-query'
import { apiGet } from '../api/client'
import type { DeskData } from './deskView'

/**
 * The Desk: what needs you, is in progress and is to review, in any Project. Read again whenever the server says something
 * changed, as when a Run is Answered, Retried, Accepted or Cancelled, or a Session changes state.
 */
export function useDesk() {
  return useQuery({
    queryKey: ['desk'],
    queryFn: () => apiGet<DeskData>('/desk'),
  })
}
