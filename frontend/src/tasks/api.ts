import { applyMove } from './applyMove'
import {
  keepPreviousData,
  skipToken,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query'
import { useCallback } from 'react'
import { ApiError, apiDelete, apiGet, apiPatch, apiPost, apiPut } from '../api/client'
import type { components } from '../api/schema'
import type { Models } from './modelChoices'
import type { MergeAssessment, MergeResult, PullRequestState } from './pullRequest'
import { requestTarget } from './sessionRequest'
import { uploadInOrder } from '../uploads/files'
import { uploadFile } from '../uploads/uploadFile'

export type Task = components['schemas']['TaskRead']
export type Board = components['schemas']['BoardRead']
export type TaskCreate = components['schemas']['TaskCreate']
export type TaskUpdate = components['schemas']['TaskUpdate']
export type TaskMove = components['schemas']['TaskMove']
export type TaskStart = components['schemas']['TaskStart']
/**
 * A request to open a Session for a Task: Resume its last conversation, or else Start, which alone
 * takes a Starter skill; or a New session in a Project, which makes its Task and takes none.
 */
export type OpenSessionRequest = TaskStart & {
  taskId: number | null // null for a New session, whose Task is made by the request
  projectId: number // the Task's, whose Starter skills a Start offers
  resume: boolean
}
export type NowTask = components['schemas']['NowTaskRead']
export type SyncStatus = components['schemas']['SyncStatusRead']
export type LiveSession = components['schemas']['LiveSessionRead']
export type HandoffNote = components['schemas']['HandoffNote']
export type Note = components['schemas']['NoteRead']
export type Comments = components['schemas']['CommentsRead']
export type ColumnName = Task['column']
export type SwapDestination = Exclude<ColumnName, 'now'>

/** A card on the board; Now strip cards also carry their Project's name. */
export type CardTask = Task & { project_name?: string }

/**
 * What the board offers to open for a Task without a live Session: a Resume of its last
 * conversation, a first Start, or, for a Task in Done, nothing.
 */
export function sessionOffer(task: Task): 'resume' | 'start' | null {
  if (task.column === 'done') return null
  return task.has_conversation ? 'resume' : 'start'
}

/** The Now Tasks carried by a WIP refusal (409 `wip_limit_reached`), or null for any other error. */
export function wipRefusal(error: unknown): NowTask[] | null {
  if (error instanceof ApiError && error.status === 409 && error.reason === 'wip_limit_reached') {
    return (error.data?.now_tasks as NowTask[] | undefined) ?? []
  }
  return null
}

/** A Task that is open below a Parent Task being finished. */
export type OpenChild = { id: number; title: string; column: ColumnName }

/** A Parent Task whose finishing waits for your answer about its open Child Tasks. */
export type ChildrenOpen = { taskId: number; title: string; children: OpenChild[] }

/**
 * The Parent Task refused for having open Child Tasks (409 `children_open`), with those, or null
 * for any other error. The page asks, then repeats the request with `finish_children: 'wontfix'`.
 */
export function childrenOpenRefusal(error: unknown): ChildrenOpen | null {
  if (error instanceof ApiError && error.status === 409 && error.reason === 'children_open') {
    return {
      taskId: error.data?.task_id as number,
      title: (error.data?.task_title as string | undefined) ?? '',
      children: (error.data?.children as OpenChild[] | undefined) ?? [],
    }
  }
  return null
}

/** A Task whose Session keeps its Project busy. */
export type HoldingTask = { id: number; title: string; agent: string }

/**
 * The Tasks whose Sessions keep the Project busy, carried by a refusal for that (409
 * `project_busy`), or null for any other error.
 */
export function busyRefusal(error: unknown): HoldingTask[] | null {
  if (error instanceof ApiError && error.status === 409 && error.reason === 'project_busy') {
    return (error.data?.holding_tasks as HoldingTask[] | undefined) ?? null
  }
  return null
}

/** Whether a Start or Resume was refused because Claude Code could not be launched. */
export function launchFailed(error: unknown): boolean {
  return error instanceof ApiError && error.status === 409 && error.reason === 'launch_failed'
}

/**
 * What Claude Code printed before exiting, carried by a refusal of a launch that it left as soon
 * as it started (409 `launch_failed`), or null for any other error.
 */
export function launchOutput(error: unknown): string | null {
  if (!launchFailed(error)) return null
  return ((error as ApiError).data?.output as string | null | undefined) ?? null
}

export { COLUMNS } from './columns'

/** How many Cards of Done the server gives unless asked for all of them. */
export const DONE_LIMIT = 20

// Prefix of every cached board of a Project (the "all Done" and "last 20" views).
const boardKey = (projectId: number | null) => ['board', projectId]
const boardViewKey = (projectId: number | null, allDone: boolean, withChildren = false) => [
  ...boardKey(projectId),
  withChildren ? { allDone, withChildren } : { allDone },
]
// Now is shared by all Projects, so any change can affect every cached board.
const allBoards = ['board']
const boardQuery = (projectId: number, allDone: boolean, withChildren = false) => ({
  queryKey: boardViewKey(projectId, allDone, withChildren),
  queryFn: () => {
    const asked = [allDone && 'all_done=true', withChildren && 'with_children=true'].filter(Boolean)
    return apiGet<Board>(`/projects/${projectId}/board${asked.length ? `?${asked.join('&')}` : ''}`)
  },
})

/**
 * A Project's board, with the last `DONE_LIMIT` Cards of Done, or with `allDone` every one. With
 * `withChildren`, also the Child Tasks that have no Card, as the Label filter looks in them. While
 * another view of the same Project is read, the one last read stands in (`isPlaceholderData`), so
 * that the board isn't blanked; another Project's never does.
 */
export function useBoard(projectId: number, allDone = false, withChildren = false) {
  return useQuery({
    ...boardQuery(projectId, allDone, withChildren),
    placeholderData: (previous: Board | undefined, previousQuery) =>
      previousQuery?.queryKey[1] === projectId ? previous : undefined,
  })
}

/**
 * The board as the Focus view reads it, for the Now strip: that of any Project carries it. Nothing
 * is read without a Project. Should the Project asked for change, the last board read stays until
 * the next one has come, so that what is on screen stays too.
 */
export function useFocusBoard(projectId: number | null) {
  return useQuery({
    queryKey: boardViewKey(projectId, false),
    queryFn: projectId === null ? skipToken : boardQuery(projectId, false).queryFn,
    placeholderData: keepPreviousData,
  })
}

/** Reads the boards, and all that goes with them, again. */
export function useRefetchBoards() {
  const queryClient = useQueryClient()
  return useCallback(
    () => void queryClient.invalidateQueries({ queryKey: allBoards }),
    [queryClient],
  )
}

/** A Task by its id; with null, nothing is asked: for one the board does not list, such as an old Done. */
export function useTask(taskId: number | null, placeholder?: Task) {
  return useQuery({
    // What stands in while it is read, if it is this Task's own: not another Task's.
    placeholderData: placeholder && placeholder.id === taskId ? placeholder : undefined,
    // Under the boards' key, so that whatever refetches the boards refetches this Task too.
    queryKey: [...allBoards, 'task', taskId],
    queryFn: taskId === null ? skipToken : () => apiGet<Task>(`/tasks/${taskId}`),
    retry: false, // a Task that doesn't exist will not turn up
  })
}

/**
 * The first part of the key of every Task's Comments. It is not under the boards' key, and the
 * live updates pass it over: Comments are read from GitHub only when opened or asked for again.
 */
export const COMMENTS_KEY = 'comments'

/** The Comments of a Linked Task's Issue, read each time this comes into use, and on `refetch`. */
export function useComments(taskId: number, issueNumber: number | null) {
  return useQuery({
    queryKey: [COMMENTS_KEY, taskId, issueNumber],
    // A Local Task has no Issue, so there is nothing to read.
    queryFn:
      issueNumber === null ? skipToken : () => apiGet<Comments>(`/tasks/${taskId}/comments`),
    gcTime: 0, // forgotten once out of use, so that the next opening starts afresh
    // Tried while the browser reports itself offline too: cdeck may well be reachable.
    networkMode: 'always',
    retry: false, // a failure shows at once, with the button to try again
    refetchInterval: false,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  })
}

/** The Notes of a Task, oldest first. Under the boards' key, so live updates read them again. */
export function useNotes(taskId: number) {
  return useQuery({
    queryKey: [...allBoards, 'notes', taskId],
    queryFn: () => apiGet<Note[]>(`/tasks/${taskId}/notes`),
  })
}

export function useAddNote(taskId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (text: string) => apiPost<Note>(`/tasks/${taskId}/notes`, { text }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: allBoards }),
  })
}

export function useEditNote() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ id, text }: { id: number; text: string }) =>
      apiPatch<Note>(`/notes/${id}`, { text }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: allBoards }),
  })
}

export function useDeleteNote() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => apiDelete(`/notes/${id}`),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: allBoards }),
  })
}

type LiveSessions = { list: LiveSession[]; error: null } | { list: null; error: string }

/** The live Sessions of all Projects, or why they can't be listed. */
export function useLiveSessions() {
  return useQuery({
    // Under the boards' key, so that whatever refetches the boards refetches this list too.
    queryKey: [...allBoards, 'sessions'],
    // A failure is an answer too: it shows at once, and stays shown while the next refetch runs.
    queryFn: () =>
      apiGet<LiveSession[]>('/sessions').then(
        (list): LiveSessions => ({ list, error: null }),
        (error: Error): LiveSessions => ({ list: null, error: error.message }),
      ),
  })
}

/**
 * How many Sessions of all Projects are waiting on you, in Needs input or Ready; undefined while
 * the Sessions can't be listed.
 */
export function useWaitingCount(): number | undefined {
  return useLiveSessions().data?.list?.filter(
    ({ session_state: state }) => state === 'needs_input' || state === 'ready',
  ).length
}

export function useCreateTask(projectId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: TaskCreate) => apiPost<Task>(`/projects/${projectId}/tasks`, body),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: allBoards }),
  })
}

/**
 * Upload files for a Task, one after another, each named in its body as it arrives. Gives those
 * that failed, and why. It goes on should whatever asked for it leave the screen.
 */
export function useAttachFiles() {
  const refetchBoards = useRefetchBoards()
  return useCallback(
    async (taskId: number, files: File[]) => {
      const failed = await uploadInOrder(files, (file) =>
        uploadFile(`/tasks/${taskId}/files`, file),
      )
      refetchBoards() // which show the Task's new body
      return failed
    },
    [refetchBoards],
  )
}

export function useUpdateTask(taskId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: TaskUpdate) => apiPatch<Task>(`/tasks/${taskId}`, body),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: allBoards }),
  })
}

/** Set the text of a Task's Handoff note; empty or blank text clears it. */
export function useSetHandoffNote(
  taskId: number,
  /** Called once the boards show what was saved, even if the caller has been unmounted. */
  onSaved: (task: Task, text: string) => void,
) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (text: string) => apiPut<Task>(`/tasks/${taskId}/handoff-note`, { text }),
    onSuccess: async (task, text) => {
      await queryClient.invalidateQueries({ queryKey: allBoards })
      onSaved(task, text)
    },
  })
}

/** Set, change or clear (with `track: null`) a Task's Track, as your own act. */
export function useSetTrack(taskId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: { track: Task['track']; reason?: string | null }) =>
      apiPut<Task>(`/tasks/${taskId}/track`, body),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: allBoards }),
  })
}

/**
 * Where a Task's Pull request stands, which asks GitHub whether its branch has one. It is read
 * afresh whenever the view using it appears, and again when `unfinishedRun` changes, which the
 * answer depends on. Pass `false` for `enabled` where the Task has no Worktree branch.
 */
export function usePullRequest(taskId: number, unfinishedRun: boolean, enabled = true) {
  return useQuery({
    queryKey: ['pull-request', taskId, unfinishedRun],
    queryFn: () => apiGet<PullRequestState>(`/tasks/${taskId}/pull-request`),
    enabled,
    staleTime: 0,
    gcTime: 0,
    retry: false,
  })
}

/** Push the Task's branch and open a draft Pull request from it, with the title and body given. */
export function useOpenPullRequest(taskId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: { title: string; body: string }) =>
      apiPost<PullRequestState>(`/tasks/${taskId}/pull-request`, body),
    onSuccess: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: allBoards }),
        queryClient.invalidateQueries({ queryKey: ['pull-request', taskId] }),
      ]),
  })
}

/**
 * What the Merge dialog shows, read when it opens and read again on demand. It writes nothing.
 * Never kept: a branch moves, and what was read before is not what the Merge would do.
 */
export function useMergeAssessment(taskId: number) {
  return useQuery({
    queryKey: ['merge-assessment', taskId],
    queryFn: () => apiGet<MergeAssessment>(`/tasks/${taskId}/merge`),
    staleTime: 0,
    gcTime: 0,
    retry: false,
    refetchOnWindowFocus: false,
  })
}

/** What a press of Merge sends. */
export type MergeBody = {
  title: string
  body: string
  method?: string
  expected_head: string
}

/** Merge the Task's Pull request. Afterwards every query is read again: the Task, its Run and the boards moved. */
export function useMergeTask(taskId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: MergeBody) => apiPost<MergeResult>(`/tasks/${taskId}/merge`, body),
    onSuccess: () => queryClient.invalidateQueries(),
  })
}

/**
 * Refetches the boards once a request has been answered. A success waits for the fresh boards. A
 * refusal doesn't, so its reason shows at once: a refetch can be slow to give up, as on an archived
 * Project's board.
 */
function useRefetchBoardsWhenSettled() {
  const queryClient = useQueryClient()
  return (_data: unknown, error: Error | null) => {
    const refetch = queryClient.invalidateQueries({ queryKey: allBoards })
    return error ? undefined : refetch
  }
}

/**
 * What the user has confirmed of a deletion of a Task. `children` says what becomes of its Child
 * Tasks: kept, which is the default, or deleted with it.
 */
export type DeleteConfirmations = {
  stopSession: boolean
  discardUnfinished: boolean
  children?: 'keep' | 'delete'
}

/**
 * Delete a Task, removing its Worktree. One with a live Session is only deleted if `stopSession`
 * confirms stopping it, and one whose Worktree holds unfinished work only if `discardUnfinished`
 * confirms discarding that (see `unfinishedWorkRefusal`). A refusal's message says why.
 */
export function useDeleteTask(taskId: number) {
  const refetchBoards = useRefetchBoardsWhenSettled()
  return useMutation({
    mutationFn: ({ stopSession, discardUnfinished, children }: DeleteConfirmations) => {
      const query = new URLSearchParams()
      if (stopSession) query.set('stop_session', 'true')
      if (discardUnfinished) query.set('discard_unfinished', 'true')
      if (children === 'delete') query.set('children', 'delete')
      return apiDelete(`/tasks/${taskId}${query.size > 0 ? `?${query}` : ''}`)
    },
    // Also after a refusal, so the board shows a Session it didn't know of and the next try warns.
    onSettled: refetchBoards,
  })
}

/**
 * Remove a Task's Worktree, keeping its branch. With `discardUnfinished` false, one holding
 * unfinished work is refused (see `unfinishedWorkRefusal`). A refusal's message says why.
 */
export function useRemoveWorktree(taskId: number) {
  const refetchBoards = useRefetchBoardsWhenSettled()
  return useMutation({
    mutationFn: (discardUnfinished: boolean) =>
      apiDelete(`/tasks/${taskId}/worktree${discardUnfinished ? '?discard_unfinished=true' : ''}`),
    // Also after a refusal, so the board shows a Session or a removal it didn't know of.
    onSettled: refetchBoards,
  })
}

/**
 * What unfinished work a Worktree holds, carried by a refusal to remove it, or to delete its Task,
 * without discarding that (409 `worktree_unfinished`), or null for any other error.
 */
export function unfinishedWorkRefusal(error: unknown): string | null {
  if (error instanceof ApiError && error.status === 409 && error.reason === 'worktree_unfinished') {
    return (error.data?.unfinished as string | undefined) ?? ''
  }
  return null
}

/** Link a Local Task to an open Issue. A refusal's message says why. */
export function useLinkTask(taskId: number) {
  const refetchBoards = useRefetchBoardsWhenSettled()
  return useMutation({
    mutationFn: (issueNumber: number) =>
      apiPost<Task>(`/tasks/${taskId}/link`, { issue_number: issueNumber }),
    // Also after a refusal, which can mean the board shown here is out of date.
    onSettled: refetchBoards,
  })
}

/** Start or Resume a Session for a Task, or open a New session. A refusal's message says why. */
export function useOpenSession() {
  const refetchBoards = useRefetchBoardsWhenSettled()
  return useMutation({
    mutationFn: (request: OpenSessionRequest) => {
      const { path, body } = requestTarget(request)
      return apiPost<Task>(path, body)
    },
    onSettled: refetchBoards,
  })
}

/** Stop a Task's Session. One that has already ended is not an error. */
export function useStopSession() {
  const refetchBoards = useRefetchBoardsWhenSettled()
  return useMutation({
    mutationFn: (taskId: number) => apiPost<Task>(`/tasks/${taskId}/stop`, undefined),
    onSettled: refetchBoards,
  })
}

/** "Sync now". A failed Sync arrives as `last_error` in the result, not as a failed request. */
export function useSyncProject(projectId: number) {
  const refetchBoards = useRefetchBoardsWhenSettled()
  return useMutation({
    mutationFn: () => apiPost<SyncStatus>(`/projects/${projectId}/sync`, undefined),
    onSettled: refetchBoards,
  })
}

/** The position that moves a Task to the bottom of a Column: past the end of any. */
export const BOTTOM = Number.MAX_SAFE_INTEGER

/**
 * Move a Task. The board of `projectId`, if there is one, shows the move at once, and goes back
 * should the move fail. A refusal's message says why.
 */
export function useMoveTask(projectId: number | null, allDone = false, withChildren = false) {
  const queryClient = useQueryClient()
  const refetchBoards = useRefetchBoardsWhenSettled()
  const key = boardViewKey(projectId, allDone, withChildren)
  return useMutation({
    // Tried while the browser reports itself offline too, so that it fails, rather than waits
    // with the board showing a move not made.
    networkMode: 'always',
    mutationFn: ({ taskId, ...body }: TaskMove & { taskId: number }) =>
      apiPost<Task>(`/tasks/${taskId}/move`, body),
    onMutate: async ({ taskId, column, position }) => {
      await queryClient.cancelQueries({ queryKey: key })
      const previous = queryClient.getQueryData<Board>(key)
      if (previous && projectId !== null) {
        queryClient.setQueryData(key, applyMove(previous, projectId, taskId, column, position))
      }
      return { previous }
    },
    onError: (_error, _vars, context) => {
      if (context?.previous) queryClient.setQueryData(key, context.previous)
    },
    onSettled: refetchBoards,
  })
}

export const MODELS_KEY = ['models']

/** The models each Agent offers, and the global Default model. */
export function useModels() {
  return useQuery({
    queryKey: MODELS_KEY,
    queryFn: () => apiGet<Models>('/models'),
  })
}

/** Add one of cdeck's own Labels to a Task, or take one off, as your own act. */
export function useTaskLabels(taskId: number) {
  const queryClient = useQueryClient()
  const onSuccess = () => queryClient.invalidateQueries({ queryKey: allBoards })
  const add = useMutation({
    // `runsAnswered`: the Runs you agreed to Cancel, after a refusal for Queued Runs (`wontfix`).
    mutationFn: ({ name, runsAnswered }: { name: string; runsAnswered?: number[] }) =>
      apiPost<Task>(`/tasks/${taskId}/labels`, { name, runs_answered: runsAnswered }),
    onSuccess,
  })
  const remove = useMutation({
    mutationFn: (name: string) =>
      apiDelete(`/tasks/${taskId}/labels?name=${encodeURIComponent(name)}`),
    onSuccess,
  })
  return { add, remove }
}

export type LabelTrigger = components['schemas']['LabelTrigger']

/** The Labels that a live Trigger names for the Task's Project, with the Workflow each begins. */
export function useLabelTriggers(taskId: number) {
  return useQuery({
    queryKey: ['tasks', taskId, 'label-triggers'],
    queryFn: () => apiGet<LabelTrigger[]>(`/tasks/${taskId}/label-triggers`),
  })
}

/** Put a Task under a Parent Task, move it to another, or take it out (null), as your own act. */
export function useSetParent(taskId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (parentId: number | null) =>
      apiPut<Task>(`/tasks/${taskId}/parent`, { parent_id: parentId }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: allBoards }),
  })
}

export type TaskChoice = components['schemas']['TaskChoiceRead']

/**
 * Every open Task of the Task's Project that it may be put under, with Child Tasks that have no
 * Card among them, and not those below it or those the rule for blockers refuses.
 */
export function useParentChoices(taskId: number) {
  return useQuery({
    // Under the boards' key, so that whatever refetches the boards refetches this too.
    queryKey: [...allBoards, 'parent-choices', taskId],
    queryFn: () => apiGet<TaskChoice[]>(`/tasks/${taskId}/parent-choices`),
  })
}

/**
 * The Tasks of the Task's Project to offer as its blocker, with Child Tasks that have no Card among
 * them: none in Done, not itself, nor above or below it, nor one that would make them Blocked by
 * each other.
 */
export function useBlockerChoices(taskId: number) {
  return useQuery({
    queryKey: [...allBoards, 'blocker-choices', taskId],
    queryFn: () => apiGet<TaskChoice[]>(`/tasks/${taskId}/blocker-choices`),
  })
}

/** Release the Claim on a Task, as your own act: you may release any. */
export function useReleaseClaim(taskId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: () => apiDelete(`/tasks/${taskId}/claim`),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: allBoards }),
  })
}

/** Add and remove the blockers of a Task, as your own act. The server refuses a loop and the like. */
export function useTaskBlockers(taskId: number) {
  const queryClient = useQueryClient()
  const onSuccess = () => queryClient.invalidateQueries({ queryKey: allBoards })
  const add = useMutation({
    mutationFn: (blockerId: number) =>
      apiPost<Task>(`/tasks/${taskId}/blockers`, { blocker_id: blockerId }),
    onSuccess,
  })
  const remove = useMutation({
    // `runsAnswered`: the Runs you agreed to start, after a refusal for Queued Runs.
    mutationFn: ({ blockerId, runsAnswered }: { blockerId: number; runsAnswered?: number[] }) =>
      apiDelete(
        `/tasks/${taskId}/blockers/${blockerId}`,
        runsAnswered ? { runs_answered: runsAnswered } : undefined,
      ),
    onSuccess,
  })
  return { add, remove }
}
