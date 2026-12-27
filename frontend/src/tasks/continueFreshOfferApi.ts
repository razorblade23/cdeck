import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiGet, apiPut } from '../api/client'
import type { OfferSetting } from './continueFreshBar'

const OFFER_KEY = ['continue-fresh-offer']

/** The setting for the offer of Continue fresh in the bars. */
export function useContinueFreshOffer() {
  return useQuery({
    queryKey: OFFER_KEY,
    queryFn: () => apiGet<OfferSetting>('/continue-fresh-offer'),
  })
}

function useSetPart<T>(path: string, body: (value: T) => unknown) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (value: T) => apiPut<void>(`/continue-fresh-offer/${path}`, body(value)),
    // Awaited, so that what was chosen shows until it is read back.
    onSuccess: () => queryClient.invalidateQueries({ queryKey: OFFER_KEY }),
  })
}

export function useSetContinueFreshShown() {
  return useSetPart('shown', (shown: boolean) => ({ shown }))
}

/** A value that is no whole number from 1 to 100 is refused by the server, with its reason. */
export function useSetContinueFreshPercentage() {
  return useSetPart('percentage', (percentage: number) => ({ percentage }))
}
