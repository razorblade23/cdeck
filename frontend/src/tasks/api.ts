import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiDelete, apiGet, apiPatch, apiPost } from '../api/client'
import type { components } from '../api/schema'

export type Task = components['schemas']['TaskRead']
export type Board = components['schemas']['BoardRead']
export type TaskCreate = components['schemas']['TaskCreate']
export type TaskUpdate = components['schemas']['TaskUpdate']
export type TaskMove = components['schemas']['TaskMove']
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

/** The board as it will look after a move; mirrors the server's rule (past the end means the bottom). */
export function applyMove(board: Board, taskId: number, column: ColumnName, position: number): Board {
  const task = COLUMNS.flatMap((c) => board[c.name]).find((t) => t.id === taskId)
  if (!task) return board
  const next = { ...board }
  for (const c of COLUMNS) next[c.name] = board[c.name].filter((t) => t.id !== taskId)
  const target = [...next[column]]
  target.splice(Math.min(position, target.length), 0, { ...task, column })
  next[column] = target
  return next
}

export function useMoveTask(projectId: number) {
  const queryClient = useQueryClient()
  const key = boardKey(projectId)
  return useMutation({
    mutationFn: ({ taskId, ...body }: TaskMove & { taskId: number }) =>
      apiPost<Task>(`/tasks/${taskId}/move`, body),
    onMutate: async ({ taskId, column, position }) => {
      await queryClient.cancelQueries({ queryKey: key })
      const previous = queryClient.getQueryData<Board>(key)
      if (previous) queryClient.setQueryData(key, applyMove(previous, taskId, column, position))
      return { previous }
    },
    onError: (_error, _vars, context) => {
      if (context?.previous) queryClient.setQueryData(key, context.previous)
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: key }),
  })
}
