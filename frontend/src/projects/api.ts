import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiGet, apiPatch, apiPost } from '../api/client'
import type { components } from '../api/schema'
import { WORKFLOW_VALIDITY_KEYS } from '../workflows/api'
import { projectColourStyle } from './colour'
import { PROJECT_DRAFTS_KEY } from './projectDraftApi'

export type Project = components['schemas']['ProjectRead']
export type ProjectCreate = components['schemas']['ProjectCreate']
export type ProjectUpdate = components['schemas']['ProjectUpdate']

const PROJECTS_KEY = ['projects']

export function useProjects() {
  return useQuery({ queryKey: PROJECTS_KEY, queryFn: () => apiGet<Project[]>('/projects') })
}

/** The GitHub repo (`owner/name`) of a Project, for markdown references; undefined without one. */
export function useProjectRepo(projectId: number): string | undefined {
  return useProjects().data?.find((p) => p.id === projectId)?.github_repo ?? undefined
}

/**
 * The style that marks an element as a Project's, for a caller that has only its id. While the
 * Projects load it is transparent, so that a wrong colour never flashes; with no such Project, or
 * none loaded, it is the automatic colour.
 */
export function useProjectColourStyle(projectId: number) {
  const projects = useProjects()
  if (projects.isPending) return { '--project-colour': 'transparent' }
  const project = projects.data?.find((p) => p.id === projectId)
  return projectColourStyle(project ?? { id: projectId, colour: null })
}

export function useArchivedProjects({ enabled = true }: { enabled?: boolean } = {}) {
  return useQuery({
    enabled,
    queryKey: [...PROJECTS_KEY, 'archived'],
    queryFn: () => apiGet<Project[]>('/projects?archived=true'),
  })
}

/** Whether the Project's Parallel Sessions switch can be turned on, which the server asks git. */
export function useParallelSessionsAvailability(id: number) {
  return useQuery({
    queryKey: [...PROJECTS_KEY, id, 'parallel-sessions'],
    queryFn: () =>
      apiGet<components['schemas']['ParallelSessionsRead']>(`/projects/${id}/parallel-sessions`),
  })
}

/**
 * The merge methods the Project's repository allows, asked of GitHub by the server. Asked only
 * while Edit project is open, so that opening or saving the form never waits for GitHub.
 */
export function useMergeMethods(id: number) {
  return useQuery({
    queryKey: [...PROJECTS_KEY, id, 'merge-methods'],
    queryFn: () =>
      apiGet<components['schemas']['MergeMethodsRead']>(`/projects/${id}/merge-methods`),
    staleTime: 0,
    gcTime: 0,
  })
}

/** Archive or unarchive; both lists change either way (the key prefix covers both). */
export function useSetArchived(id: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (archived: boolean) =>
      apiPost<Project>(`/projects/${id}/${archived ? 'archive' : 'unarchive'}`, undefined),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: PROJECTS_KEY }),
  })
}

export function useCreateProject() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: ProjectCreate) => apiPost<Project>('/projects', body),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: PROJECTS_KEY }),
  })
}

export function useUpdateProject(id: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: ProjectUpdate) => apiPatch<Project>(`/projects/${id}`, body),
    // A repo change alters the board too: its Linked Tasks become Local Tasks. The Kinds and
    // Areas decide whether a Workflow file is valid, and with the Tracks what a Task runs.
    onSuccess: (_saved, body) => {
      const routing = body.kinds || body.areas || body.tracks
      // A Draft's summary compares it with the Project as saved.
      const keys = [
        PROJECTS_KEY,
        PROJECT_DRAFTS_KEY,
        ...(routing ? WORKFLOW_VALIDITY_KEYS : []),
      ]
      // The boards are read again behind the save; the form waits only for what it shows.
      void queryClient.invalidateQueries({ queryKey: ['board'] })
      return Promise.all(keys.map((queryKey) => queryClient.invalidateQueries({ queryKey })))
    },
  })
}
