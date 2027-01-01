import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiGet, apiPut } from '../api/client'
import type { components } from '../api/schema'

export type StepMemory = components['schemas']['StepMemoryRead']

const STEP_MEMORY_KEY = ['step-memory']

/** The setting for the memory limit of each step, and why there can be none on this machine. */
export function useStepMemory() {
  return useQuery({
    queryKey: STEP_MEMORY_KEY,
    queryFn: () => apiGet<StepMemory>('/step-memory'),
  })
}

function useSetPart<T>(path: string, body: (value: T) => unknown) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (value: T) => apiPut<void>(`/step-memory/${path}`, body(value)),
    // Awaited, so that what was chosen shows until it is read back.
    onSuccess: () => queryClient.invalidateQueries({ queryKey: STEP_MEMORY_KEY }),
  })
}

export function useSetStepMemoryLimited() {
  return useSetPart('limited', (limited: boolean) => ({ limited }))
}

/** A value that is no whole number from 1 to 1024 is refused by the server, with its reason. */
export function useSetStepMemoryGigabytes() {
  return useSetPart('gigabytes', (gigabytes: number) => ({ gigabytes }))
}
