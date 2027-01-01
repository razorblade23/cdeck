import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiGet, apiPost } from '../api/client'
import type { Task } from './api'
import { rereadBoards, saveTask } from './savedAnswers'
import { previewOutdated, type PublishPreview } from './publishPreview'

const previewKey = (taskId: number) => ['board', 'task', taskId, 'publish-preview']

/** The preview of Publishing a Local Task, read each time it comes into use. */
export function usePublishPreview(taskId: number) {
  return useQuery({
    queryKey: previewKey(taskId),
    queryFn: () => apiGet<PublishPreview>(`/tasks/${taskId}/publish`),
    retry: false,
    gcTime: 0,
  })
}

/** Publish the Task as the preview showed it. A refusal's message says why. */
export function usePublishTask(taskId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (digest: string) => apiPost<Task>(`/tasks/${taskId}/publish`, { digest }),
    onSuccess: (task) => saveTask(queryClient, task),
    onError: (error) => {
      // After a refusal because the Task changed, the preview is read again to be shown.
      if (previewOutdated(error)) void queryClient.invalidateQueries({ queryKey: previewKey(taskId) })
      rereadBoards(queryClient)
    },
  })
}
