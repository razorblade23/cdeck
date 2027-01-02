import {
  type QueryClient,
  useIsMutating,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query'
import { apiDelete, apiGet, apiPost } from '../api/client'
import { discardDraftMutation } from './discardDraft'
import { clearSent, steerDraftName } from './runDrafts'
import { FILE_KEY } from './fileRequests'
import type { DispatchModel } from '../tasks/modelChoices'
import { markRuns, saveTask, writeSaved } from '../tasks/savedAnswers'
import {
  acceptRun,
  answerRun,
  beginRunChildren,
  beginRunNext,
  dispatchRun,
  extendRun,
  getEvidence,
  getIssueChange,
  getOldBranch,
  getRunChildren,
  getRunNext,
  getRunText,
  replyToAsking,
  resumeAttempt,
  retryRun,
  getParentRetry,
  runOnTrack,
  type RunChildrenStart,
  steerRun,
} from './runRequests'
import { FAST_POLL_MS, SLOW_POLL_MS } from '../polling'
import { logPollMs, steeringPending } from './attemptLines'
import type { RaisedLimits } from './failureDock'
import { notesByTask } from './triggerNotes'
import type { components } from '../api/schema'

export type WorkflowEntry = components['schemas']['WorkflowRead']
export type WorkflowOverview = components['schemas']['WorkflowOverviewRead']
export type WorkflowDraft = components['schemas']['WorkflowDraftRead']
export type WorkflowDraftSummary = components['schemas']['WorkflowDraftSummaryRead']
export type WorkflowSheet = components['schemas']['SheetRead']
export type ApprovedTaskText = components['schemas']['ApprovedText']
export type ParentRetry = components['schemas']['ParentRetryRead']
export type Run = components['schemas']['RunRead']
export type RunStep = components['schemas']['StepRead']
export type RunAttempt = components['schemas']['AttemptRead']
export type Evidence = components['schemas']['EvidenceRead']
export type AskingReply = components['schemas']['AskingReply']
export type TrackPickRead = components['schemas']['TrackPickRead']
export type RunSummary = components['schemas']['RunSummary']
export type TriggerNote = components['schemas']['TriggerNoteRead']
export type ProjectRun = components['schemas']['ProjectRun']

/** Queries under this key are not read again when the server says something changed. */
export const SHEET_KEY = 'dispatch-sheet'

/**
 * What to read again after a change that can make a Workflow file valid or invalid, such as to the
 * Backends or to a Project's Kinds.
 */
export const WORKFLOW_VALIDITY_KEYS = [['workflows'], ['tasks'], ['projects'], [FILE_KEY], [SHEET_KEY]]

/**
 * The Workflows a Task's `▷ Workflow` menu lists, read from their files when asked. Pass `false`
 * until the menu is open, so that nothing is read for a Card that is never asked.
 */
export function useWorkflows(taskId: number, enabled: boolean) {
  return useQuery({
    queryKey: ['tasks', taskId, 'workflows'],
    queryFn: () => apiGet<WorkflowEntry[]>(`/tasks/${taskId}/workflows`),
    enabled,
    // Files are read when listed, so a menu opened again lists them afresh.
    staleTime: 0,
    gcTime: 0,
  })
}

/** Every Workflow file, whatever the Project, read from the files when the tab is opened. */
export function useAllWorkflows(enabled = true) {
  return useQuery({
    enabled,
    queryKey: ['workflows'],
    queryFn: () => apiGet<WorkflowOverview[]>('/workflows'),
    staleTime: 0,
    gcTime: 0,
  })
}

/** The Drafts Agents have submitted, for the Workflows tab to mark. */
export function useWorkflowDrafts() {
  return useQuery({
    queryKey: ['workflow-drafts'],
    queryFn: () => apiGet<WorkflowDraft[]>('/workflow-drafts'),
    staleTime: 0,
    gcTime: 0,
  })
}

/** What a Draft changes against its file as it is now. */
export function readWorkflowDraftSummary(fileId: string) {
  return apiGet<WorkflowDraftSummary>(`/workflow-drafts/${encodeURIComponent(fileId)}/summary`)
}

/** Discard a Draft: drop it, leaving its file as it is. */
export function useDiscardWorkflowDraft() {
  const queryClient = useQueryClient()
  return useMutation(discardDraftMutation(queryClient))
}

/** What a Draft changes against its file, read once as the Draft is opened. */
export function useWorkflowDraftSummary(fileId: string) {
  return useQuery({
    queryKey: ['workflow-drafts', fileId, 'summary'],
    queryFn: () => readWorkflowDraftSummary(fileId),
    staleTime: 'static',
    refetchInterval: false,
    gcTime: 0,
    retry: false,
  })
}

/**
 * The Step outline of a Workflow and the Issue text Dispatching it would approve. Read once, as
 * the sheet opens, and never again behind the user's back: the text on screen is what is sent.
 */
export function useSheet(taskId: number, workflowId: string) {
  return useQuery({
    queryKey: [SHEET_KEY, taskId, workflowId],
    queryFn: () => apiGet<WorkflowSheet>(`/tasks/${taskId}/workflows/${workflowId}/sheet`),
    staleTime: Infinity,
    gcTime: 0,
    retry: false,
  })
}

/**
 * A Run a request answered with shows at once, and its Task is marked as having one, or not. All
 * else is read again behind it, as a Run changes its Task, the Cards and the lists of Runs.
 */
function saveRun(queryClient: QueryClient, run: Run) {
  const queryKey = ['runs', run.id]
  return writeSaved(
    queryClient,
    () => {
      queryClient.setQueryData(queryKey, run)
      markRuns(queryClient, [run])
    },
    { cancel: [queryKey, ['board']], reread: [[]] },
  )
}

/** What `▷ Run` would do for each Task of a Project, read from the picked files now. */
export function useTrackPicks(projectId: number) {
  return useQuery({
    queryKey: ['projects', projectId, 'track-picks'],
    queryFn: () => apiGet<TrackPickRead[]>(`/projects/${projectId}/track-picks`),
    staleTime: 0,
  })
}

/** `▷ Run`: Dispatch the Workflow picked for the Task's Track, approving the text shown. */
export function useTrackRun(taskId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (vars: {
      approved: ApprovedTaskText | null
      /** The chosen model with its Agent, or null (or left out) for Default. */
      model?: DispatchModel | null
    }) => runOnTrack(taskId, vars),
    onSuccess: (run) => saveRun(queryClient, run),
  })
}

/** Dispatch a Workflow on a Task, approving the text the sheet showed, and give the new Run. */
export function useDispatch(taskId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (vars: {
      workflowId: string
      approved: ApprovedTaskText | null
      /** The chosen model with its Agent, or null (or left out) for Default. */
      model?: DispatchModel | null
    }) => dispatchRun(taskId, vars),
    onSuccess: (run) => saveRun(queryClient, run),
  })
}

/**
 * What Run children would carry out on a Parent Task, read once as the dialog opens and not again
 * behind the user's back: the plan on screen is what a confirmation approves.
 */
export function useRunChildrenPlan(taskId: number) {
  return useQuery({
    queryKey: [SHEET_KEY, 'run-children', taskId],
    queryFn: () => getRunChildren(taskId),
    staleTime: Infinity,
    gcTime: 0,
    retry: false,
  })
}

/** Begin Run children, and give the new Parent Run. */
export function useBeginRunChildren(taskId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (vars: RunChildrenStart) => beginRunChildren(taskId, vars),
    onSuccess: (run) => saveRun(queryClient, run),
  })
}

/**
 * What Run Next would Dispatch on a Project now, read once as the dialog opens and not again behind
 * the user's back: the plan on screen is what a confirmation approves.
 */
export function useRunNextPlan(projectId: number) {
  return useQuery({
    queryKey: [SHEET_KEY, 'run-next', projectId],
    queryFn: () => getRunNext(projectId),
    staleTime: Infinity,
    gcTime: 0,
    retry: false,
  })
}

/** Run Next on the Tasks ticked, approving the plan the digest stands for. */
export function useBeginRunNext(projectId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (vars: { taskIds: number[]; digest: string }) => beginRunNext(projectId, vars),
    onSuccess: ({ runs }) =>
      writeSaved(queryClient, () => markRuns(queryClient, runs), { reread: [[]] }),
  })
}

/** The latest Run of each Task of a Project that has had one, for the Cards. */
export function useRunSummaries(projectId: number) {
  return useQuery({
    queryKey: ['projects', projectId, 'run-summaries'],
    queryFn: () => apiGet<RunSummary[]>(`/projects/${projectId}/run-summaries`),
    select: (found) => new Map(found.map((summary) => [summary.task_id, summary])),
  })
}

/** The notes dropped label gains left on a Project's Tasks, by Task, for the Cards. */
export function useTriggerNotes(projectId: number) {
  return useQuery({
    queryKey: ['projects', projectId, 'trigger-notes'],
    queryFn: () => apiGet<TriggerNote[]>(`/projects/${projectId}/trigger-notes`),
    select: notesByTask,
  })
}

/** Dismiss a note from its Card. */
export function useDismissTriggerNote() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (noteId: number) => apiDelete(`/trigger-notes/${noteId}`),
    onSuccess: (_, noteId) =>
      writeSaved(
        queryClient,
        () =>
          queryClient.setQueriesData<TriggerNote[]>(
            {
              predicate: ({ queryKey }) =>
                queryKey[0] === 'projects' && queryKey[2] === 'trigger-notes',
            },
            (notes) => notes?.filter((note) => note.id !== noteId),
          ),
        { cancel: [['projects']], reread: [[]] },
      ),
    onError: () => void queryClient.invalidateQueries(),
  })
}

/** A Project's Runs, grouped on the Workflows page; its Queued Runs say their order. */
export function useProjectRuns(projectId: number) {
  return useQuery({
    queryKey: ['projects', projectId, 'runs'],
    queryFn: () => apiGet<ProjectRun[]>(`/projects/${projectId}/runs`),
  })
}

/** A Run, read every 2 s while a running Attempt of it has a Steering message Pending. */
export function useRun(runId: number) {
  return useQuery({
    queryKey: ['runs', runId],
    queryFn: () => apiGet<Run>(`/runs/${runId}`),
    refetchInterval: (query) =>
      query.state.data && steeringPending(query.state.data) ? FAST_POLL_MS : SLOW_POLL_MS,
  })
}

/** Whether the Run is ready to merge, as far as known; null where there is nothing to say. */
export function useRunReadiness(runId: number) {
  return useQuery({
    queryKey: ['runs', runId, 'readiness'],
    queryFn: () => apiGet<components['schemas']['ReadinessRead'] | null>(`/runs/${runId}/readiness`),
    refetchInterval: SLOW_POLL_MS,
  })
}

/** Cancel an unfinished Run, which stops its Agent step, and give it as it is then. */
export function useCancelRun(runId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: () => apiPost<Run>(`/runs/${runId}/cancel`, undefined),
    onSuccess: (run) => saveRun(queryClient, run),
  })
}

/** A Task's Runs, the newest first. */
export function useTaskRuns(taskId: number) {
  return useQuery({
    queryKey: ['tasks', taskId, 'runs'],
    queryFn: () => apiGet<Run[]>(`/tasks/${taskId}/runs`),
  })
}

/**
 * The log of an Attempt, read-only, while it is open; every 2 s while the Attempt is running. That
 * covers watching a Pending Steering message, which only a running Attempt has. Its end is a change
 * the server pushes, which reads the log once more. Nothing is polled while the page is hidden.
 */
export function useAttemptLog(
  runId: number,
  attemptId: number,
  enabled: boolean,
  state: string,
) {
  return useQuery({
    refetchInterval: logPollMs(state),
    queryKey: ['runs', runId, 'attempts', attemptId, 'log'],
    queryFn: () =>
      apiGet<{ events: { [key: string]: unknown }[] }>(
        `/runs/${runId}/attempts/${attemptId}/log`,
      ),
    enabled,
  })
}

/** Retry a failed Run from its failed Step, approving the text shown and raising limits. */
export function useRetry(runId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (vars: {
      limits: RaisedLimits
      approved: ApprovedTaskText | null
      children?: { [taskId: string]: ApprovedTaskText }
    }) => retryRun(runId, vars),
    onSuccess: (run) => saveRun(queryClient, run),
  })
}

/**
 * What a Retry of a Parent Run cancelled At a Join would bring back, read once and again only when
 * `refetch` is called: the texts on screen are those a press approves. Not read for any other Run.
 */
export function useParentRetry(runId: number, enabled: boolean) {
  return useQuery({
    queryKey: [SHEET_KEY, 'parent-retry', runId],
    queryFn: () => getParentRetry(runId),
    enabled,
    staleTime: 'static',
    gcTime: 0,
    retry: false,
  })
}

/**
 * Accept the branch and tag changes a failed Step made, and carry the Run on past it, approving
 * the text shown. Nothing is restored.
 */
export function useAccept(runId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (vars: { approved: ApprovedTaskText | null }) => acceptRun(runId, vars),
    onSuccess: (run) => saveRun(queryClient, run),
  })
}

/** Answer the Gate a Run waits at. The Answer is final. */
export function useAnswer(runId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (vars: components['schemas']['RunAnswer']) => answerRun(runId, vars),
    onSuccess: (run) => saveRun(queryClient, run),
  })
}

/**
 * Answer the questions a Run is Asking, which runs its Step again, or carry on without
 * answering. Either is final. The Run is read afresh even when refused, as the questions on
 * screen may be stale.
 */
export function useReplyToAsking(runId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (vars: AskingReply) => replyToAsking(runId, vars),
    onSuccess: (run) => saveRun(queryClient, run),
    onError: () => void queryClient.invalidateQueries(),
  })
}

/**
 * Whether the Issue differs now from the copy the Run holds, for the warning a Gate shows. Read
 * once as the dock opens, and not again when the server says something changed.
 */
export function useIssueChange(runId: number, enabled: boolean, round?: number | string) {
  return useQuery({
    // An Asking Run's rounds each read it again.
    queryKey: [SHEET_KEY, 'issue-change', runId, round],
    queryFn: () => getIssueChange(runId),
    enabled,
    staleTime: Infinity,
    gcTime: 0,
    retry: false,
  })
}

/**
 * The merged blockers whose work the Task's branch lacks, for the page of any unfinished Run but
 * a Child Run: read once as it opens, and again when `round` changes.
 */
export function useOldBranch(runId: number, enabled: boolean, round?: string) {
  return useQuery({
    // Read again when `round` changes, as a blocker is merged or the Run moves on; git isn't polled.
    queryKey: [SHEET_KEY, 'old-branch', runId, round],
    queryFn: () => getOldBranch(runId),
    enabled,
    staleTime: Infinity,
    gcTime: 0,
    retry: false,
  })
}

/**
 * What the Run page's evidence section shows besides the Run: the diff stats of the Task's branch
 * and its Pull request. Pass `false` until the section is open: it is read once as it opens, and
 * neither on each poll of the Run nor when the server says something changed.
 */
export function useEvidence(runId: number, enabled: boolean) {
  return useQuery({
    queryKey: [SHEET_KEY, 'evidence', runId],
    queryFn: () => getEvidence(runId),
    enabled,
    staleTime: Infinity,
    gcTime: 0,
    retry: false,
  })
}

/**
 * The Issue text Retrying or Accepting a Run would approve, whatever became of its Workflow file.
 * Read once as the dock opens, as the Dispatch sheet is: the text on screen is what is sent.
 */
export function useRunText(runId: number) {
  return useQuery({
    queryKey: [SHEET_KEY, 'run-text', runId],
    queryFn: () => getRunText(runId),
    // Not even invalidating every query, as other actions here do, reads it again.
    staleTime: 'static',
    gcTime: 0,
    retry: false,
  })
}

/**
 * Send a running Agent step a Steering message. The Run is read afresh whatever the answer, as
 * the step may have ended. An accepted message leaves the kept draft, and `sending` says that one
 * is on its way: both also for a page mounted anew since it was sent.
 */
export function useSteer(runId: number, attemptId: number) {
  const queryClient = useQueryClient()
  const mutationKey = ['steer', runId, attemptId]
  const sending = useIsMutating({ mutationKey }) > 0
  const steer = useMutation({
    mutationKey,
    mutationFn: (text: string) => steerRun(runId, { attemptId, text }),
    // Here, not given to `mutate`: that one doesn't run once the page is gone.
    onSuccess: (run, text) => {
      clearSent(runId, steerDraftName(attemptId), text)
      return saveRun(queryClient, run)
    },
    onError: () => void queryClient.invalidateQueries(),
  })
  return { ...steer, sending }
}

/** Give the running Agent step more time before its time limit. A refusal says why. */
export function useExtendTime(runId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (vars: { attemptId: number; minutes: number }) => extendRun(runId, vars),
    onSuccess: (run) => saveRun(queryClient, run),
    onError: () => void queryClient.invalidateQueries(),
  })
}

/** Resume an Attempt's conversation in a Session, once its Run has ended. A refusal says why. */
export function useResumeAttempt(runId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (attemptId: number) => resumeAttempt(runId, attemptId),
    // The answer is the Task, which now has a Session.
    onSuccess: async (task) => {
      await saveTask(queryClient, task)
      void queryClient.invalidateQueries()
    },
    onError: () => void queryClient.invalidateQueries(),
  })
}
