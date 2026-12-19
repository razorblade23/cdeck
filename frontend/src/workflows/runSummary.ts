/** What the Dispatch sheet, the Run page's header and notes, the Desk and the Card say of Runs. */
// The `.ts` extension lets node's test runner load this file.
import { blockerNames } from '../tasks/blockers.ts'
import { taskNumber } from '../tasks/taskNumber.ts'
import { isUnfinished, runListLabel, runStateLabel } from './runStates.ts'

/** A Task a Queued Run waits for, before its first Step. */
export type HeldTask = { id: number; title: string; state: 'open' | 'unmerged' }

/** `T-4`, or `T-4 and 2 more`: the Card's and Desk's short way to say which Tasks hold a Run. */
const heldShort = (held: readonly HeldTask[]) => {
  const names =
    held.length === 1
      ? taskNumber(held[0].id)
      : `${taskNumber(held[0].id)} and ${held.length - 1} more`
  return held.every((h) => h.state === 'unmerged') ? `${names} to be merged` : names
}

const isOrAre = (tasks: readonly unknown[]) => (tasks.length === 1 ? 'is' : 'are')
const itOrThey = (tasks: readonly unknown[]) => (tasks.length === 1 ? 'it' : 'they')
const itsOrTheir = (tasks: readonly unknown[]) => (tasks.length === 1 ? 'its' : 'their')

/** The Tasks that hold a Run: the open ones, which Block its Task, and those in Done but unmerged. */
const splitHeld = (held: readonly HeldTask[]) => ({
  open: held.filter((h) => h.state === 'open'),
  unmerged: held.filter((h) => h.state === 'unmerged'),
})

/** `T-12 Schema is in Done, but its branch is not merged yet.` for the Tasks in Done, unmerged. */
const unmergedSentence = (unmerged: readonly HeldTask[]) =>
  `${blockerNames(unmerged)} ${isOrAre(unmerged)} in Done, but ${itsOrTheir(unmerged)} branch is not merged yet.`

/** What the Dispatch sheet says where its Task's blockers would hold the Run; null if none. */
export function heldNote(held: readonly HeldTask[]): string | null {
  if (held.length === 0) return null
  const { open, unmerged } = splitHeld(held)
  if (open.length === 0) {
    return `Waiting for ${blockerNames(unmerged)} to be merged: ${unmergedSentence(unmerged)} The Run will wait, with nothing begun, until ${itOrThey(unmerged)} ${isOrAre(unmerged)} merged.`
  }
  if (unmerged.length === 0) {
    return `Blocked by ${blockerNames(open)}. The Run will wait, with nothing begun, until it is Done and merged.`
  }
  return `Blocked by ${blockerNames(open)}. ${unmergedSentence(unmerged)} The Run will wait, with nothing begun, until every one is Done and merged.`
}

/** The warning on an unfinished Run's page that its Task's branch lacks a merged blocker's work. */
export function oldBranchWarning(
  lacking: readonly Pick<HeldTask, 'id' | 'title'>[],
): string | null {
  if (lacking.length === 0) return null
  return `This Task's branch was made before ${blockerNames(lacking)} was merged, so it lacks that work. cdeck merges nothing into it: bring the work in yourself.`
}

/** Said at a Gate and on a waiting Run when the Task's text changed since you approved it. */
export const TEXT_CHANGED_WARNING = 'The Task’s text has changed since you approved it.'

/** Said where the Issue can't be read, so that nobody can tell if the Task's text changed. */
export const TEXT_UNREADABLE_WARNING =
  'Whether the Task’s text has changed since you approved it can’t be told: its Issue can’t be read now.'

/** Whether the old-branch warning applies: any unfinished Run, but a Child Run. */
export function oldBranchApplies(run: { state: string; parent?: unknown }): boolean {
  return isUnfinished(run.state) && !run.parent
}

/** What a waiting Run's checks are read again for: what it waits for, its state and its Steps. */
export function waitingKey(run: {
  state: string
  steps: readonly unknown[]
  held_by?: readonly HeldTask[]
}): string {
  const held = (run.held_by ?? []).map((h) => `${h.id}:${h.state}`).join(',')
  return `${run.state}|${run.steps.length}|${held}`
}

/**
 * Whether a Run is a waiting one, whose page checks that its Task's text or branch moved on: it
 * is Queued with no Step reached and is no Child Run.
 */
export function isWaitingRun(run: {
  state: string
  steps: readonly unknown[]
  parent?: unknown
}): boolean {
  return run.state === 'queued' && run.steps.length === 0 && !run.parent
}

type SummarySource = {
  run_id: number
  state: string
  step_key: string | null
  queued_for?: string | null
  queued_reset?: string | null
  held_by?: HeldTask[]
  parent_run_id?: number | null
  child_run_count?: number
  issue_edit_note?: string | null
}

/** What a Card says of the Runs its Task's latest Run is linked to, each opening that Run. */
export function cardRunLinks(
  run: SummarySource | undefined,
): { runId: number; text: string }[] {
  if (!run) return []
  const links = []
  if (run.parent_run_id != null) {
    links.push({
      runId: run.parent_run_id,
      text: 'Child Run · open the Parent Run',
    })
  }
  if (run.child_run_count) {
    const n = run.child_run_count
    links.push({
      runId: run.run_id,
      text: `${n} Child ${n === 1 ? 'Run' : 'Runs'}`,
    })
  }
  if (run.issue_edit_note) {
    links.push({ runId: run.run_id, text: 'Issue was edited after cdeck wrote it' })
  }
  return links
}

const QUEUED_SHORT: Record<string, string> = {
  stopping: 'waiting for a cancelled step to stop',
  cap: 'waiting for a free place',
  read_only_cap: 'waiting for a free place for read-only steps',
  ceiling: 'waiting for a free place across all Projects',
  session: 'waiting for its Session to end',
  worktree: 'waiting for its Worktree',
  plan_limit: 'waiting for the Plan limits',
  blocker: 'waiting for the Child Run it builds on',
  task_blocked: 'waiting for its blockers',
}

/** A short reason a Queued Run waits, for the Card; null where none was recorded. */
export function queuedShort(
  queuedFor: string | null | undefined,
  heldBy?: readonly HeldTask[],
): string | null {
  if (queuedFor === 'task_blocked' && heldBy && heldBy.length > 0) {
    return `waiting for ${heldShort(heldBy)}`
  }
  return (queuedFor && QUEUED_SHORT[queuedFor]) || null
}

/**
 * Why a Queued Run waits, as a sentence for the Run page; a Plan limit says when it resets. Null
 * where the Run isn't Queued or no reason was recorded.
 */
export function queuedReason(
  run: {
    state: string
    queued_for?: string | null
    queued_reset?: string | null
    held_by?: readonly HeldTask[]
  },
  formatTime: (utc: string) => string = (utc) => new Date(utc).toLocaleString(),
): string | null {
  if (run.state !== 'queued') return null
  switch (run.queued_for) {
    case 'stopping':
      return 'Queued: a cancelled Agent step on this Task is still stopping. It starts once that has.'
    case 'cap':
      return 'Queued: another Agent step is running, and only so many run at once.'
    case 'read_only_cap':
      return 'Queued: as many read-only steps are running as the limit for them allows. It starts when one ends; steps that change files do not count.'
    case 'ceiling':
      return 'Queued: As many Agent steps are running across all Projects as the ceiling allows.'
    case 'session':
      return "Queued: the Task has a Session open. The step starts when it ends; it won't stop it."
    case 'worktree':
      return "Queued: waiting for the Task's Worktree to be made."
    case 'blocker':
      return 'Queued: it builds on another Child Run, and starts once that one has Completed. If that one is Cancelled, this is Cancelled too; if it Fails, this waits for its Retry.'
    case 'task_blocked': {
      const { open, unmerged } = splitHeld(run.held_by ?? [])
      if (open.length === 0 && unmerged.length > 0) {
        return `Queued: waiting for ${blockerNames(unmerged)} to be merged. ${unmergedSentence(unmerged)} Nothing has begun: the Run starts, in its turn, once ${itOrThey(unmerged)} ${isOrAre(unmerged)} merged.`
      }
      const names = open.length > 0 ? `: ${blockerNames(open)}` : ''
      const merge = unmerged.length > 0 ? ` ${unmergedSentence(unmerged)}` : ''
      return `Queued: the Task is Blocked and nothing has begun. The Run starts, in its turn, once every blocker is in Done and merged${names}.${merge}`
    }
    case 'plan_limit': {
      const reset = run.queued_reset ? ` The limit resets at ${formatTime(run.queued_reset)}.` : ''
      return `Queued: a Plan limit is at or above the threshold you set. It starts once the limits fall below it.${reset}`
    }
    default:
      return null
  }
}

export type CardRunLine = {
  runId: number
  /**
   * `working` while Running or At a Join, `queued` while it waits its turn; `gate` (At a Gate or
   * Asking) and `failed` are tinted, as they need you; `quiet` is Last Run.
   */
  tone: 'working' | 'queued' | 'gate' | 'failed' | 'quiet'
  /** The icon before the line, none for Last Run. */
  icon: 'pulse' | 'childTasks' | 'hourglass' | 'needsInput' | 'alert' | null
  /** The state in words, which leads the line. */
  state: string
  /** What follows the state: the Step and why it waits, joined by " · ". Null where there is none. */
  detail: string | null
}

/**
 * What a Card says of its Task's latest Run: its state, then the name of the Step while it is
 * Queued or Running and why a Queued Run waits; a quiet "Last Run" line once it ended. Nothing for
 * a Task that has had no Run.
 */
export function cardRunLine(run: SummarySource | undefined): CardRunLine | null {
  if (!run) return null
  const runId = run.run_id
  const join = (...parts: (string | null | undefined)[]) =>
    parts.filter((part): part is string => !!part).join(' · ') || null
  switch (run.state) {
    case 'running':
      return {
        runId,
        tone: 'working',
        icon: 'pulse',
        state: runStateLabel(run.state),
        detail: join(run.step_key),
      }
    case 'queued':
      return {
        runId,
        tone: 'queued',
        icon: 'hourglass',
        state: runStateLabel(run.state),
        detail: join(run.step_key, queuedShort(run.queued_for, run.held_by)),
      }
    case 'asking':
    case 'at_gate':
      return { runId, tone: 'gate', icon: 'needsInput', state: runListLabel(run.state), detail: null }
    case 'at_join':
      return {
        runId,
        tone: 'working',
        icon: 'childTasks',
        state: runStateLabel(run.state),
        detail: null,
      }
    case 'failed':
      return { runId, tone: 'failed', icon: 'alert', state: runStateLabel(run.state), detail: null }
    default:
      return {
        runId,
        tone: 'quiet',
        icon: null,
        state: `Last Run: ${runStateLabel(run.state)}`,
        detail: null,
      }
  }
}

/** A length of time as seconds, or minutes, or hours; `null` is a time that was not recorded. */
export function formatDuration(milliseconds: number | null): string {
  if (milliseconds === null) return 'unknown'
  if (milliseconds < 60_000) return `${(milliseconds / 1000).toFixed(1)} s`
  const minutes = Math.floor(milliseconds / 60_000)
  if (minutes < 60) {
    const seconds = Math.floor((milliseconds % 60_000) / 1000)
    return seconds === 0 ? `${minutes} min` : `${minutes} min ${seconds} s`
  }
  return `${Math.floor(minutes / 60)} h ${minutes % 60} min`
}

/** A time the server sent, which is UTC whether or not it says so with its zone. */
const utcTime = (at: string) => Date.parse(/(Z|[+-]\d\d:\d\d)$/.test(at) ? at : `${at}Z`)

/** A number of minutes as it reads: whole where it is, else to a tenth. */
export const minutesText = (minutes: number) =>
  String(Number.isInteger(minutes) ? minutes : Math.round(minutes * 10) / 10)

/**
 * Whether a running step is near its time limit: 10 minutes or less left, or a fifth of the limit
 * or less where the limit is under 50 minutes. The server's near-limit Notification uses the same rule.
 */
function nearTimeLimit(minutesLeft: number, limit: number): boolean {
  return minutesLeft <= Math.min(10, limit / 5)
}

/** How far a running Attempt is into its time limit, in whole minutes. */
export type RunningTime = {
  /** "42 min of 60 min", or "42 min" where there is no time limit. */
  used: string
  /** "18 min left", "under 1 min left" or "time limit reached"; null where there is no limit. */
  left: string | null
  /** Whether `left` is near the limit, which shows it in amber. */
  near: boolean
  /** For the Desk: "42 of 60 min", or "42 min". */
  short: string
}

/** The time of an Attempt that started at `startedAt` (UTC) with a limit in minutes, at `now`. */
export function runningTime(startedAt: string, limit: unknown, now: number): RunningTime {
  const elapsed = Math.max(0, now - utcTime(startedAt))
  const used = Math.floor(elapsed / 60_000)
  if (typeof limit !== 'number' || !(limit > 0)) {
    return { used: `${used} min`, left: null, near: false, short: `${used} min` }
  }
  const remaining = limit * 60_000 - elapsed
  const left =
    remaining <= 0
      ? 'time limit reached'
      : remaining < 60_000
        ? 'under 1 min left'
        : `${Math.ceil(remaining / 60_000)} min left`
  const of = minutesText(limit)
  // Past the limit while the step stops, it has used the whole of it.
  const shown = remaining <= 0 ? of : String(used)
  return {
    used: `${shown} min of ${of} min`,
    left,
    near: nearTimeLimit(remaining / 60_000, limit),
    short: `${shown} of ${of} min`,
  }
}

export const usd = (amount: number) => `$${amount.toFixed(2)}`

type CostedStep = {
  attempts: {
    cost_usd: number | null
    state: string
    backend?: string | null
    token_limit?: number | null
  }[]
}

/**
 * The estimated cost of a Run over every Attempt of its Steps; null where there are none. Where
 * some cost isn't known the sum is only a minimum, and says why: an Attempt is still running, so
 * its cost isn't due yet, or it ended without one being reported. An Attempt on a local Backend
 * costs none, which is not unknown.
 */
export function totalCost(steps: CostedStep[]): string | null {
  const all = steps.flatMap((step) => step.attempts)
  if (all.length === 0) return null
  // An Agent that counts tokens reports no cost at all, which is not unknown, and never $0.
  const unreportedAgent = all.filter((a) => !a.backend && typeof a.token_limit === 'number')
  const notReported = unreportedAgent.length > 0 ? ' · Codex cost not reported' : ''
  const attempts = all.filter((a) => !a.backend && typeof a.token_limit !== 'number')
  if (attempts.length === 0) {
    return unreportedAgent.length > 0 ? 'Total cost not reported' : 'Total cost none (local)'
  }
  const known = attempts.flatMap((a) => (a.cost_usd === null ? [] : [a.cost_usd]))
  if (known.length === 0) return `Total cost unknown${notReported}`
  const sum = `${usd(known.reduce((total, cost) => total + cost, 0))} (estimate)`
  const unreported = attempts.filter((a) => a.cost_usd === null)
  if (unreported.length === 0) return `Total cost ${sum}${notReported}`
  const running = unreported.filter((a) => a.state === 'running').length
  const ended = unreported.length - running
  return [
    `At least ${sum}`,
    ended > 0 && (ended === 1 ? "1 Attempt's cost unknown" : `${ended} Attempts' costs unknown`),
    running > 0 && `${running} ${running === 1 ? 'Attempt' : 'Attempts'} still running`,
  ]
    .filter(Boolean)
    .join(' · ') + notReported
}

/** What the user is asked before a Run is Cancelled. */
export function cancelQuestion(run: {
  workflow_name: string
  task_title: string
  children?: { state: string }[]
}): string {
  const unfinished = (run.children ?? []).filter((c) => isUnfinished(c.state)).length
  const also =
    unfinished > 0
      ? ` Its ${unfinished} unfinished Child ${unfinished === 1 ? 'Run is' : 'Runs are'} cancelled too.`
      : ''
  return (
    `Cancel the Run of ${run.workflow_name} on “${run.task_title}”? Its Agent step is stopped, ` +
    `and what it had done stays as it is.${also}`
  )
}

const CANCELLED_BY: Record<string, string> = {
  user: 'Cancelled by you.',
  task_done: 'Cancelled because its Task went to Done.',
  task_deleted: 'Cancelled because its Task was deleted.',
  given_up:
    'Given up: its Task was finished after it Failed, so the Run of its parent goes on without it.',
  blocker_cancelled: 'Cancelled because the Child Run it builds on was Cancelled.',
  parent_cancelled:
    'Cancelled because its Parent Run was Cancelled. Retry the Parent Run to carry it on.',
  blocker_dropped: 'Cancelled because a blocker it waited for was dropped as wontfix.',
}

/** Who Cancelled a Run, in words, or null for a Run that was not Cancelled. */
export function cancelledNote(run: {
  state: string
  cancelled_by: string | null
  dropped_blocker_id?: number | null
  dropped_blocker_title?: string | null
  parent?: { run_id: number; state: string } | null
}): string | null {
  if (failedWithEndedParent(run)) {
    return run.parent?.state === 'cancelled'
      ? 'Failed, and its Parent Run was Cancelled. Retry the Parent Run to carry it on.'
      : 'Failed, and its Parent Run has ended, so it can\'t be retried on its own.'
  }
  if (run.state !== 'cancelled') return null
  if (run.cancelled_by === 'blocker_dropped' && run.dropped_blocker_id != null) {
    const blocker = `${taskNumber(run.dropped_blocker_id)} ${run.dropped_blocker_title ?? ''}`.trim()
    return (
      `Cancelled because ${blocker} was dropped as wontfix: the work this Run was to build ` +
      'on will never exist. Dispatch again to go on without it.'
    )
  }
  return (run.cancelled_by && CANCELLED_BY[run.cancelled_by]) || 'Cancelled.'
}

/**
 * Whether a Failed Child Run's Parent Run has ended (Cancelled, Failed or Completed): as the
 * backend, it is retried only while its Parent is unfinished.
 */
function failedWithEndedParent(run: {
  state: string
  parent?: { state: string } | null
}): boolean {
  return run.state === 'failed' && !!run.parent && !isUnfinished(run.parent.state)
}

/**
 * The Parent Run a Child Run was Cancelled with, or a Failed Child Run's Parent that has ended;
 * null for any other Run. Such a Child Run has no Retry of its own.
 */
export function cancelledWithParent(run: {
  state: string
  cancelled_by: string | null
  parent?: { run_id: number; state: string } | null
}): number | null {
  if (failedWithEndedParent(run)) return run.parent?.run_id ?? null
  if (run.state !== 'cancelled' || run.cancelled_by !== 'parent_cancelled') return null
  return run.parent?.run_id ?? null
}

type LinkSource = {
  run_id: number
  task_title: string
  workflow_name: string
  state: string
}

/** What the Dispatch sheet says when the Run may merge without the user, or null. */
export const mergeApprovalLine = (sheet: { merges_without_you?: boolean }): string | null =>
  sheet.merges_without_you
    ? 'This Run may merge its Pull request without you. Dispatching it approves that.'
    : null

/** What a Run says of the Runs it is linked to: its Parent Run, its Approval and its Child Runs. */
type RunLinks = {
  parent: { runId: number; text: string } | null
  approval: string | null
  children: { runId: number; text: string }[]
}

export function runLinks(run: {
  parent?: LinkSource | null
  approval?: { gate: string; answer: string | null } | null
  children?: LinkSource[]
}): RunLinks {
  const answer = run.approval?.answer ? ` “${run.approval.answer}”` : ''
  return {
    parent: run.parent
      ? {
          runId: run.parent.run_id,
          text: `Child Run of ${run.parent.workflow_name} on “${run.parent.task_title}”`,
        }
      : null,
    approval: run.approval
      ? `Approved by your Answer${answer} at Gate ${run.approval.gate}.`
      : null,
    children: (run.children ?? []).map((c) => ({
      runId: c.run_id,
      text: `${c.task_title} · ${runStateLabel(c.state)}`,
    })),
  }
}

/** The notice for a Run that reached a step that changes files, or null for one that did not. */
export function reviewNotice(run: { reached_file_changing_step: boolean }): string | null {
  return run.reached_file_changing_step
    ? "Review this Run's code like a stranger's pull request: an Agent that read an Issue wrote it."
    : null
}
