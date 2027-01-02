import type { Priority } from './priority'
import { applyMove } from './applyMove'
import {
  keepPreviousData,
  type QueryClient,
  skipToken,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query'
import { useCallback, useEffect } from 'react'
import { ApiError, apiDelete, apiGet, apiPatch, apiPost, apiPut } from '../api/client'
import type { components } from '../api/schema'
import { deleteTaskPath, type DeleteConfirmations } from './deleteTask'
import type { Models } from './modelChoices'
import type { CategoryOrPlain } from './noteCategory'
import {
  FRESH_MS,
  KEPT_MS,
  MERGE_ASSESSMENT_KEY,
  type MergeAssessment,
  type MergeBody,
  type MergeProgress,
  type PullRequestState,
  type ResolveStarted,
} from './pullRequest'
import {
  forgetNote,
  forgetTask,
  rereadBoards,
  saveNote,
  saveSyncStatus,
  saveTask,
  type Sent,
  writeSaved,
} from './savedAnswers'
import { requestTarget } from './sessionRequest'
import { uploadInOrder } from '../uploads/files'
import { uploadFile } from '../uploads/uploadFile'

/** Any Column a Task may be in, Intake among them, which is none of the Board's. */
export type ColumnName = components['schemas']['TaskRead']['column']
/** The Columns the Board lists, and the only ones you put a Task in by hand. */
export type BoardColumnName = Exclude<ColumnName, 'intake'>
export type Task = components['schemas']['TaskRead']
export type Board = Omit<components['schemas']['BoardRead'], 'now'> & { now: NowTask[] }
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
export type NotesComingBack = components['schemas']['NotesComingBack']
export type Comments = components['schemas']['CommentsRead']
export type SwapDestination = Exclude<BoardColumnName, 'now'>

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

/** A Task that is open below a Parent Task being finished. */
export type OpenChild = { id: number; number: number; title: string; column: ColumnName }

/** A Parent Task whose finishing waits for your answer about its open Child Tasks. */
export type ChildrenOpen = { taskId: number; title: string; children: OpenChild[] }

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

// Prefix of every cached board of a Project (the "all Done" and "last ones" views).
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
 * A Project's board, with the last `done_limit` Cards of Done, or with `allDone` every one. With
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
    // Tried while the browser reports itself offline too, so that the read settles: the panel waits
    // for it before it can be used again.
    networkMode: 'always',
    refetchOnReconnect: true, // which `always` would turn off
  })
}

/** A Project's Task by its number, as `T-42` names it in that Project's text. */
export function useTaskByNumber(projectId: number | null, number: number) {
  return useQuery({
    queryKey: [...allBoards, 'task-number', projectId, number],
    queryFn:
      projectId === null
        ? skipToken
        : () => apiGet<Task>(`/projects/${projectId}/tasks/by-number/${number}`),
    retry: false, // a number the Project doesn't have will not turn up
  })
}

/**
 * The first part of the key of every Task's Comments. It is not under the boards' key, and the
 * live updates pass it over: Comments are read from GitHub only when opened or asked for again.
 */
export const COMMENTS_KEY = 'comments'

/**
 * The Comments of a Linked Task's Issue, read each time this comes into use, and on `refetch`.
 * `before`, read another way, shows until they are.
 */
export function useComments(taskId: number, issueNumber: number | null, before?: Comments) {
  return useQuery({
    queryKey: [COMMENTS_KEY, taskId, issueNumber],
    // A Local Task has no Issue, so there is nothing to read.
    queryFn:
      issueNumber === null ? skipToken : () => apiGet<Comments>(`/tasks/${taskId}/comments`),
    initialData: issueNumber === null ? undefined : before,
    initialDataUpdatedAt: 0, // read all the same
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

/** The Superseded Notes that deleting the Task would make current again, read when asked. */
export function notesComingBack(taskId: number) {
  return apiGet<NotesComingBack>(`/tasks/${taskId}/notes-coming-back`)
}

export function useAddNote(taskId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: { text: string; category?: CategoryOrPlain }) =>
      apiPost<Note>(`/tasks/${taskId}/notes`, body),
    onSuccess: (note) => saveNote(queryClient, note),
  })
}

export function useEditNote() {
  const queryClient = useQueryClient()
  return useMutation({
    // `from` is the text the edit began with: files added to the Note since are kept.
    // Without a `category` the Note keeps its own.
    mutationFn: ({
      id,
      text,
      from,
      category,
    }: {
      id: number
      text: string
      from: string
      category?: CategoryOrPlain
    }) => apiPatch<Note>(`/notes/${id}`, { text, text_from: from, category }),
    onSuccess: (note) => saveNote(queryClient, note),
  })
}

/**
 * Mark a Note as Superseded by a Note, or by a Task of its Project named by its number, or, with
 * `current`, take the mark off. Neither shows the Note as edited.
 */
export function useMarkNote(projectId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async ({
      id,
      by,
    }: {
      id: number
      by: { noteId: number } | { taskNumber: number } | { current: true }
    }) => {
      const body =
        'current' in by
          ? by
          : 'noteId' in by
            ? { superseded_by_note_id: by.noteId }
            : {
                superseded_by_task_id: (
                  await apiGet<Task>(`/projects/${projectId}/tasks/by-number/${by.taskNumber}`)
                ).id,
              }
      return apiPatch<Note>(`/notes/${id}/mark`, body)
    },
    onSuccess: (note) => saveNote(queryClient, note),
  })
}

export function useDeleteNote() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => apiDelete(`/notes/${id}`),
    onSuccess: (_, id) => forgetNote(queryClient, id),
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
    onSuccess: (task, body) => saveTask(queryClient, task, body),
  })
}

/** What files are attached to: a Task, or with `noteId` one of its Notes. */
export type FileTarget = { taskId: number; noteId?: number }

/**
 * Upload files for a Task, one after another, each named in its body, or in the Note, as it
 * arrives. Gives those that failed, and why. It goes on should whatever asked for it leave the
 * screen.
 */
export function useAttachFiles() {
  const queryClient = useQueryClient()
  return useCallback(
    async ({ taskId, noteId }: FileTarget, files: File[]) => {
      const query: Record<string, string> = noteId === undefined ? {} : { note_id: String(noteId) }
      const failed = await uploadInOrder(files, (file) =>
        uploadFile(`/tasks/${taskId}/files`, file, query),
      )
      // Which show the new body or Note. A Note's Notes are waited for, as an upload answers with
      // neither and the Note is not to be edited as it was; the boards are not waited for.
      rereadBoards(queryClient)
      if (noteId !== undefined) {
        const notes = { queryKey: [...allBoards, 'notes', taskId] }
        await queryClient.refetchQueries(notes, { cancelRefetch: false })
      }
      return failed
    },
    [queryClient],
  )
}

export function useUpdateTask(taskId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: TaskUpdate) => apiPatch<Task>(`/tasks/${taskId}`, body),
    onSuccess: (task) => saveTask(queryClient, task),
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
      await saveTask(queryClient, task)
      onSaved(task, text)
    },
  })
}

/**
 * The Track follows from the Assessment, and so does what `▷ Run` would begin, which the answer
 * doesn't say: the Task's pick is dropped, so that none is offered until it is read again.
 */
function saveAssessment(queryClient: QueryClient, task: Task) {
  const picks = ['projects', task.project_id, 'track-picks']
  return Promise.all([
    saveTask(queryClient, task),
    writeSaved(
      queryClient,
      () =>
        queryClient.setQueryData<{ task_id: number }[]>(picks, (found) =>
          found?.filter((pick) => pick.task_id !== task.id),
        ),
      { cancel: [picks], reread: [['projects']] },
    ),
  ])
}

/** Set or change a Task's Assessment, as your own act. The Track follows from the Project's rules. */
export function useSetAssessment(taskId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: {
      kind: string
      effort: string
      areas: string[]
      reason?: string | null
    }) => apiPut<Task>(`/tasks/${taskId}/assessment`, body),
    onSuccess: (task) => saveAssessment(queryClient, task),
  })
}

/** Clear a Task's Assessment, which leaves it untriaged. */
export function useClearAssessment(taskId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: () => apiDelete<Task>(`/tasks/${taskId}/assessment`),
    onSuccess: (task) => saveAssessment(queryClient, task),
  })
}

/** Set a Task's own Priority, or take it off with null, which an unfinished Run doesn't stop. */
export function useSetPriority(taskId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (priority: Priority | null) =>
      apiPut<Task>(`/tasks/${taskId}/priority`, { priority }),
    onSuccess: (task) => saveTask(queryClient, task),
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
    onSuccess: (state) => {
      const pullRequest = ['pull-request', taskId]
      return writeSaved(
        queryClient,
        () => queryClient.setQueriesData({ queryKey: pullRequest }, state),
        { cancel: [allBoards, pullRequest], reread: [allBoards, pullRequest] },
      )
    },
  })
}

const mergeAssessmentQuery = (taskId: number) => ({
  queryKey: [MERGE_ASSESSMENT_KEY, taskId],
  queryFn: () => apiGet<MergeAssessment>(`/tasks/${taskId}/merge`),
  staleTime: FRESH_MS,
  gcTime: KEPT_MS,
  retry: false,
})

/**
 * What the Merge dialog shows. It writes nothing. The dialog reads it again as it opens if it is
 * more than a minute old, and then at the slow poll, never at a live update.
 */
export function useMergeAssessment(taskId: number) {
  return useQuery({ ...mergeAssessmentQuery(taskId), refetchOnWindowFocus: false })
}

/**
 * Read the assessment before the dialog is opened, while `wanted`, and keep it a few minutes. One
 * with another title or description than `state`, which live updates keep current, is out of date
 * and thrown away. While the dialog is open, pass `false` for `wanted`: it keeps what it shows until
 * its slow poll, and what is kept is looked at again once it closes.
 */
export function useReadMergeAhead(
  taskId: number,
  wanted: boolean,
  state: PullRequestState | undefined,
) {
  const queryClient = useQueryClient()
  const { title, body } = state ?? {}
  useEffect(() => {
    if (title === undefined) return
    const queryKey = [MERGE_ASSESSMENT_KEY, taskId]
    const kept = queryClient.getQueryData<MergeAssessment>(queryKey)
    if (kept && kept.title === title && kept.body === body) return
    queryClient.removeQueries({ queryKey, type: 'inactive' })
  }, [queryClient, taskId, wanted, title, body])
  useEffect(() => {
    if (wanted) void queryClient.prefetchQuery(mergeAssessmentQuery(taskId))
  }, [queryClient, taskId, wanted, title, body])
}

const mergeProgressKey = (taskId: number) => ['merge-progress', taskId]

/** How the latest merge of the Task is going, as the server remembers it. */
export function useMergeProgress(taskId: number) {
  return useQuery({
    queryKey: mergeProgressKey(taskId),
    queryFn: () => apiGet<MergeProgress>(`/tasks/${taskId}/merge/progress`),
    staleTime: 0,
  })
}

/** Start merging the Task's Pull request. It answers at once, with the merge still working. */
export function useMergeTask(taskId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: MergeBody) => apiPost<MergeProgress>(`/tasks/${taskId}/merge`, body),
    onSuccess: (progress) => {
      queryClient.setQueryData(mergeProgressKey(taskId), progress)
      // Not awaited: the dialog closes on the answer. The progress is read again, as the merge
      // may have ended meanwhile.
      void queryClient.invalidateQueries({ queryKey: mergeProgressKey(taskId) })
    },
  })
}

/** **Stop waiting**: end a merge that waits for checks, merging nothing. */
export function useStopWaiting(taskId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: () => apiPost<MergeProgress>(`/tasks/${taskId}/merge/stop`, {}),
    // Also after a refusal: the merge has gone on, which the progress says.
    onSettled: () => queryClient.invalidateQueries({ queryKey: mergeProgressKey(taskId) }),
  })
}

/** Begin the Run that has an Agent resolve the Task branch's Conflict with the default branch. */
export function useResolveConflict(taskId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: () => apiPost<ResolveStarted>(`/tasks/${taskId}/merge/resolve`, {}),
    // Not waited for: the dialog says from the answer that the Run has begun.
    onSuccess: () => void queryClient.invalidateQueries(),
  })
}

/**
 * How a request that changes a Task ends: what it answered with shows at once, and the boards are
 * read again behind it, as they are after a refusal, which can mean that what is shown is out of
 * date. Neither is waited for.
 */
function useTaskSave() {
  const queryClient = useQueryClient()
  return {
    onSuccess: (task: Task, sent?: unknown) =>
      saveTask(queryClient, task, typeof sent === 'object' ? (sent as Sent) : undefined),
    onError: () => rereadBoards(queryClient),
  }
}

/**
 * Delete a Task, removing its Worktree. One with a live Session is only deleted if `stopSession`
 * confirms stopping it, one whose Worktree holds unfinished work only if `discardUnfinished`
 * confirms discarding that (see `unfinishedWorkRefusal`), and one whose deletion would start Queued
 * Runs only once `runsAnswered` names them all (see `askingAboutRuns`). A refusal's message says why.
 */
export function useDeleteTask(taskId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (confirmations: DeleteConfirmations) =>
      apiDelete(deleteTaskPath(taskId, confirmations)),
    onSuccess: (_, { children }) => forgetTask(queryClient, taskId, children === 'delete'),
    // So the board shows a Session it didn't know of and the next try warns.
    onError: () => rereadBoards(queryClient),
  })
}

/**
 * Remove a Task's Worktree, keeping its branch. With `discardUnfinished` false, one holding
 * unfinished work is refused (see `unfinishedWorkRefusal`). A refusal's message says why.
 */
export function useRemoveWorktree(taskId: number) {
  const save = useTaskSave()
  return useMutation({
    mutationFn: (discardUnfinished: boolean) =>
      apiDelete<Task>(
        `/tasks/${taskId}/worktree${discardUnfinished ? '?discard_unfinished=true' : ''}`,
      ),
    // A refusal too has the boards read, which may know of a Session or a removal.
    ...save,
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
  const save = useTaskSave()
  return useMutation({
    mutationFn: (issueNumber: number) =>
      apiPost<Task>(`/tasks/${taskId}/link`, { issue_number: issueNumber }),
    ...save,
  })
}

/** Start or Resume a Session for a Task, or open a New session. A refusal's message says why. */
export function useOpenSession() {
  const save = useTaskSave()
  return useMutation({
    mutationFn: (request: OpenSessionRequest) => {
      const { path, body } = requestTarget(request)
      return apiPost<Task>(path, body)
    },
    ...save,
  })
}

/** Stop a Task's Session. One that has already ended is not an error. */
export function useStopSession() {
  const save = useTaskSave()
  return useMutation({
    mutationFn: (taskId: number) => apiPost<Task>(`/tasks/${taskId}/stop`, undefined),
    ...save,
  })
}

/**
 * For the three requests of Continue fresh, which answer with nothing: how it goes is in the list of
 * live Sessions, so a success waits for the reread, or the button would offer the same press again.
 * A refusal doesn't, so its reason shows at once.
 */
function useRefetchBoardsForContinueFresh() {
  const queryClient = useQueryClient()
  return (_data: unknown, error: Error | null) => {
    const refetch = queryClient.invalidateQueries({ queryKey: allBoards })
    return error ? undefined : refetch
  }
}

/** Press Continue fresh on the Task's live Session. How it goes is in the list of live Sessions. */
export function useContinueFresh(taskId: number) {
  const refetchBoards = useRefetchBoardsForContinueFresh()
  return useMutation({
    mutationFn: () => apiPost<void>(`/tasks/${taskId}/continue-fresh`, undefined),
    onSettled: refetchBoards,
  })
}

/** Send the newest Continuation Note to the conversation that was cleared for it. */
export function useSendContinuationNote(taskId: number) {
  const refetchBoards = useRefetchBoardsForContinueFresh()
  return useMutation({
    mutationFn: () => apiPost<void>(`/tasks/${taskId}/continue-fresh/send-note`, undefined),
    onSettled: refetchBoards,
  })
}

/** Stop waiting for the handoff. The Agent isn't interrupted. */
export function useCancelContinueFresh(taskId: number) {
  const refetchBoards = useRefetchBoardsForContinueFresh()
  return useMutation({
    mutationFn: () => apiDelete(`/tasks/${taskId}/continue-fresh`),
    onSettled: refetchBoards,
  })
}

/** "Sync now". A failed Sync arrives as `last_error` in the result, not as a failed request. */
export function useSyncProject(projectId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: () => apiPost<SyncStatus>(`/projects/${projectId}/sync`, undefined),
    onSuccess: (status) => saveSyncStatus(queryClient, projectId, status),
    onError: () => rereadBoards(queryClient),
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
    onSuccess: (task, sent) => saveTask(queryClient, task, sent),
    onError: (_error, _vars, context) => {
      if (context?.previous) queryClient.setQueryData(key, context.previous)
      rereadBoards(queryClient)
    },
  })
}

export const MODELS_KEY = ['models']

/** The models each Agent offers, and the global Default model. */
export function useModels(enabled = true) {
  return useQuery({
    queryKey: MODELS_KEY,
    queryFn: () => apiGet<Models>('/models'),
    enabled,
  })
}

/** Add one of cdeck's own Labels to a Task, or take one off, as your own act. */
export function useTaskLabels(taskId: number) {
  const queryClient = useQueryClient()
  const onSuccess = (task: Task) => saveTask(queryClient, task)
  const add = useMutation({
    // `runsAnswered`: the Runs you agreed to Cancel, after a refusal for Queued Runs (`wontfix`).
    mutationFn: ({ name, runsAnswered }: { name: string; runsAnswered?: number[] }) =>
      apiPost<Task>(`/tasks/${taskId}/labels`, { name, runs_answered: runsAnswered }),
    onSuccess,
  })
  const remove = useMutation({
    mutationFn: (name: string) =>
      apiDelete<Task>(`/tasks/${taskId}/labels?name=${encodeURIComponent(name)}`),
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
    onSuccess: (task) => saveTask(queryClient, task),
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
    mutationFn: () => apiDelete<Task>(`/tasks/${taskId}/claim`),
    onSuccess: (task) => saveTask(queryClient, task),
  })
}

/** Add and remove the blockers of a Task, as your own act. The server refuses a loop and the like. */
export function useTaskBlockers(taskId: number) {
  const queryClient = useQueryClient()
  const onSuccess = (task: Task) => saveTask(queryClient, task)
  const add = useMutation({
    mutationFn: (blockerId: number) =>
      apiPost<Task>(`/tasks/${taskId}/blockers`, { blocker_id: blockerId }),
    onSuccess,
  })
  const remove = useMutation({
    // `runsAnswered`: the Runs you agreed to start, after a refusal for Queued Runs.
    mutationFn: ({ blockerId, runsAnswered }: { blockerId: number; runsAnswered?: number[] }) =>
      apiDelete<Task>(
        `/tasks/${taskId}/blockers/${blockerId}`,
        runsAnswered ? { runs_answered: runsAnswered } : undefined,
      ),
    onSuccess,
  })
  return { add, remove }
}
