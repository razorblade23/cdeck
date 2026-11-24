import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiDelete, apiGet, apiPatch, apiPost } from '../api/client'
import type { components } from '../api/schema'

export type Task = components['schemas']['TaskRead']
export type Board = components['schemas']['BoardRead']
export type TaskCreate = components['schemas']['TaskCreate']
export type TaskUpdate = components['schemas']['TaskUpdate']
export type ColumnName = Task['column']

export const COLUMNS: { name: ColumnName; label: string }[] = [
  { name: 'now', label: 'Now' },
  { name: 'next', label: 'Next' },
  { name: 'later', label: 'Later' },
  { name: 'done', label: 'Done' },
]

const boardKey = (projectId: number) => ['board', projectId]

export function useBoard(projectId: number) {
  return useQuery({
    queryKey: boardKey(projectId),
    queryFn: () => apiGet<Board>(`/projects/${projectId}/board`),
  })
}

export function useCreateTask(projectId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: TaskCreate) => apiPost<Task>(`/projects/${projectId}/tasks`, body),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: boardKey(projectId) }),
  })
}

export function useUpdateTask(projectId: number, taskId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: TaskUpdate) => apiPatch<Task>(`/tasks/${taskId}`, body),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: boardKey(projectId) }),
  })
}

export function useDeleteTask(projectId: number, taskId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: () => apiDelete(`/tasks/${taskId}`),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: boardKey(projectId) }),
  })
}
