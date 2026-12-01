import { useQuery } from '@tanstack/react-query'
import { apiGet } from '../api/client'
import type { components } from '../api/schema'

export type WorkflowEntry = components['schemas']['WorkflowRead']

/**
 * The Workflows a Task's `▷ Workflow` menu lists, read from their files when asked. Pass `false`
 * until the menu is open, so that nothing is read for a Card that is never asked.
 */
export function useWorkflows(taskId: number, enabled: boolean) {
  return useQuery({
    queryKey: ['tasks', taskId, 'workflows'],
    queryFn: () => apiGet<WorkflowEntry[]>(`/api/tasks/${taskId}/workflows`),
    enabled,
    // Files are read when listed, so a menu opened again lists them afresh.
    staleTime: 0,
    gcTime: 0,
  })
}
