/** What the Dispatch sheet, the Run page and the Card say of Runs, as pure functions. */
import type { components } from '../api/schema'
import { taskNumber } from '../tasks/taskNumber.ts'
import { blockerNames } from '../tasks/blockers.ts'
import { methodWords } from '../projects/merging.ts'

const STATE_LABEL: Record<string, string> = {
  queued: 'Queued',
  running: 'Running',
  at_gate: 'At a Gate',
  at_join: 'At a Join',
  asking: 'Asking',
  completed: 'Completed',
  failed: 'Failed',
  cancelled: 'Cancelled',
}

/** A Run's state as the glossary names it. */
export const runStateLabel = (state: string) => STATE_LABEL[state] ?? state

/**
 * What the Card, the header's list and the Runs tab call a Run's state: an Asking Run "Has
 * questions", which says what it needs of you, and any other as the glossary names it.
 */
export const runListLabel = (state: string) =>
  state === 'asking' ? 'Has questions' : runStateLabel(state)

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
const minutesText = (minutes: number) =>
  String(Number.isInteger(minutes) ? minutes : Math.round(minutes * 10) / 10)

/**
 * Whether a running step is near its time limit: 10 minutes or less left, or a fifth of the limit
 * or less where the limit is under 50 minutes. The server's near-limit Notification uses the same rule.
 */
export function nearTimeLimit(minutesLeft: number, limit: number): boolean {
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

/** The live time of an Attempt while it runs; null once it has ended. */
export function attemptTime(
  attempt: { state: string; started_at: string; limits: { [key: string]: unknown } },
  now: number,
): RunningTime | null {
  return attempt.state === 'running' ? runningTime(attempt.started_at, attempt.limits.minutes, now) : null
}

/** What more time the running step's row offers, in minutes. */
export const EXTEND_MINUTES = [15, 30] as const

type AttemptSource = {
  state?: string
  started_at?: string
  backend?: string | null
  cost_usd: number | null
  turns: number | null
  duration_ms: number | null
  limits: { [key: string]: unknown }
  tokens?: { [key: string]: number } | null
  // Of an Agent that limits tokens in place of spend (Codex): the limit, and those used so far.
  token_limit?: number | null
  tokens_used?: number | null
}

const usd = (amount: number) => `$${amount.toFixed(2)}`

/**
 * The figures of an Attempt against the limits it ran under. The spend is always an estimate, and
 * one that was never reported is unknown, never nothing. Given `now`, a running Attempt's time is
 * the time it has run so far, as its row shows it.
 */
export function attemptFigures(attempt: AttemptSource, now?: number): {
  time: string
  spend: string
  turns: string
  tokens: string
} {
  const { minutes, usd: maxUsd, turns: maxTurns } = attempt.limits
  const of = (value: string, limit: string | null) => (limit ? `${value} of ${limit}` : value)
  const turns = attempt.turns ?? 0
  const maxTokens = attempt.token_limit
  const counted = typeof maxTokens === 'number'
  const breakdown = tokenText(attempt.tokens)
  const live =
    now !== undefined && attempt.state === 'running' && attempt.started_at
      ? runningTime(attempt.started_at, minutes, now).used
      : null
  return {
    time: live ?? of(formatDuration(attempt.duration_ms), typeof minutes === 'number' ? `${minutes} min` : null),
    spend: attempt.backend
      ? 'none (local)'
      : counted && attempt.cost_usd === null
        ? 'cost not reported'
        : attempt.cost_usd === null
        ? of('unknown', typeof maxUsd === 'number' ? usd(maxUsd) : null)
        : `${of(usd(attempt.cost_usd), typeof maxUsd === 'number' ? usd(maxUsd) : null)} (estimate)`,
    turns:
      typeof maxTurns === 'number'
        ? `${turns} of ${maxTurns} turns`
        : counted && attempt.turns === null
          ? 'turns not reported'
          : `${turns} ${turns === 1 ? 'turn' : 'turns'}`,
    tokens: counted
      ? [
          of(
            typeof attempt.tokens_used === 'number'
              ? attempt.tokens_used.toLocaleString('en-US')
              : 'unknown',
            `${maxTokens.toLocaleString('en-US')} tokens`,
          ),
          ...(breakdown === 'tokens unknown' ? [] : [breakdown]),
        ].join(' · ')
      : breakdown,
  }
}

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

const TOKEN_NAMES: [string, string][] = [
  ['input', 'in'],
  ['output', 'out'],
  ['cache_read', 'cache read'],
  ['cache_creation', 'cache write'],
]

function tokenText(tokens: { [key: string]: number } | null | undefined): string {
  const parts = TOKEN_NAMES.flatMap(([key, name]) =>
    typeof tokens?.[key] === 'number' ? `${tokens[key].toLocaleString('en-US')} ${name}` : [],
  )
  return parts.length > 0 ? parts.join(' · ') : 'tokens unknown'
}

type Window = { utilization?: number | null; resets_at?: string | null }
type Reading = { five_hour?: Window | null; seven_day?: Window | null; status?: string } | null | undefined

/** A utilization as a percentage: the Agent's stream gives a fraction, a status line a percent. */
const percent = (utilization: number | null | undefined) =>
  typeof utilization === 'number'
    ? `${Math.round(utilization <= 1 ? utilization * 100 : utilization)}%`
    : null

/**
 * What the Attempt's Plan limit readings say, a line to a limit, with the figure at the start and
 * at the end where both are known. Never given as the Attempt's own use, as the Sessions of the
 * user draw on the same limits. Nothing where no percentage was read.
 */
export function planLimitLines(
  readings: { start?: Reading; end?: Reading } | null | undefined,
): string[] {
  const lines = (
    [
      ['five_hour', '5-hour limit'],
      ['seven_day', 'Weekly limit'],
    ] as const
  ).flatMap(([key, name]) => {
    const start = percent(readings?.start?.[key]?.utilization)
    const end = percent(readings?.end?.[key]?.utilization)
    if (start && end) return `${name}: ${start} at the start, ${end} at the end`
    if (end) return `${name}: ${end} at the end`
    if (start) return `${name}: ${start} at the start`
    return []
  })
  return lines.length > 0
    ? [...lines, 'Your Sessions draw on these limits too, so the change is not only this Attempt.']
    : []
}

export type LogLine = {
  kind: string
  text: string
  /**
   * Of a Steering message: when it was sent, and whether it is `Pending`, `Delivered` or `Not
   * delivered`. Of more time you gave the step, when.
   */
  time?: string
  state?: 'Pending' | 'Delivered' | 'Not delivered'
}

/**
 * Whether the Run page shows a composer on an Attempt: it can be steered, and the latest
 * Steering message is not still Pending, as only one may be.
 */
export const steeringComposer = (attempt: { can_steer: boolean; steering?: string | null }) =>
  attempt.can_steer && attempt.steering !== 'pending'

/** Whether a running Attempt of the Run has a Steering message Pending, which is worth watching. */
export const steeringPending = (run: {
  steps: { attempts: { state: string; steering?: string | null }[] }[]
}) =>
  run.steps.some((step) =>
    step.attempts.some((a) => a.state === 'running' && a.steering === 'pending'),
  )

/** The most characters a Steering message may have, as the backend allows. */
export const STEERING_LIMIT = 2000

/**
 * What is wrong with a Steering message before it is sent, or null where it can go: it must have
 * 1 to `STEERING_LIMIT` characters, not counting the space around it.
 */
export const steeringProblem = (text: string) => {
  const length = text.trim().length
  if (length === 0) return 'Write a message to send.'
  if (length > STEERING_LIMIT) {
    return `A Steering message can have at most ${STEERING_LIMIT} characters; this one has ${length}.`
  }
  return null
}

/** An Activity line: its text, and its age for the hover. There is no timestamp on the page. */
export type ActivityLine = { line: string; age: string }

/**
 * The Activity line of a running Agent step's Attempt, or null where there is none to show: none
 * made yet, the setting Off (the server sends none) or the Attempt not running. `age` reads
 * "updated 2 min 3 s ago" and is for the hover.
 */
export function activityLine(
  attempt: { state: string; activity_line?: string | null; activity_at?: string | null } | undefined,
  now: number,
): ActivityLine | null {
  if (!attempt || attempt.state !== 'running' || !attempt.activity_line) return null
  return { line: attempt.activity_line, age: activityAge(attempt.activity_at, now) }
}

/** How old an Activity line is, as a sentence for a `title`. */
export function activityAge(at: string | null | undefined, now: number): string {
  if (!at) return 'Activity line'
  const time = Date.parse(/(Z|[+-]\d\d:\d\d)$/.test(at) ? at : `${at}Z`)
  return `Updated ${formatDuration(Math.max(0, Math.floor((now - time) / 1000) * 1000))} ago`
}

const localTime = (utc: string) => new Date(utc).toLocaleTimeString()

/**
 * The lines of an Attempt's log, oldest first. Each Steering message is one line, with its time,
 * Pending until the event that says the Agent took it in, or that it never was; the other
 * events as `describeEvent`.
 */
export function logLines(
  events: { [key: string]: unknown }[],
  formatTime: (utc: string) => string = localTime,
  ended = false,
): LogLine[] {
  const ids = (kind: string) =>
    new Set(events.flatMap((e) => (e.kind === kind ? [String(e.id)] : [])))
  const delivered = ids('steering_delivered')
  const notDelivered = ids('steering_not_delivered')
  const sent = ids('steering_sent')
  return events.flatMap((event): LogLine[] => {
    // A message the supervisor never wrote has no `steering_sent`: its own event is its line.
    const never = event.kind === 'steering_not_delivered' && !sent.has(String(event.id))
    if (event.kind === 'steering_sent' || never) {
      const id = String(event.id)
      // On an Attempt that has ended nothing is Pending, as the backend's `steering_state` has it.
      const state = delivered.has(id)
        ? 'Delivered'
        : notDelivered.has(id) || ended
          ? 'Not delivered'
          : 'Pending'
      return [
        {
          kind: 'steering',
          text: `You: ${typeof event.text === 'string' ? event.text : ''}`,
          time: typeof event.at === 'string' ? formatTime(event.at) : '',
          state,
        },
      ]
    }
    if (event.kind === 'time_limit_extended') {
      const added = typeof event.minutes_added === 'number' ? event.minutes_added : null
      const limit = typeof event.minutes === 'number' ? event.minutes : null
      if (added === null || limit === null) return []
      return [
        {
          kind: 'extended',
          text: `You added ${minutesText(added)} min · limit now ${minutesText(limit)} min`,
          time: typeof event.at === 'string' ? formatTime(event.at) : '',
        },
      ]
    }
    const line = describeEvent(event)
    return line ? [line] : []
  })
}

/** One line of an Attempt's log, or null for an event that is not shown there. */
export function describeEvent(event: { [key: string]: unknown }): LogLine | null {
  const kind = String(event.kind)
  const text = (value: unknown) => (typeof value === 'string' ? value : '')
  switch (kind) {
    case 'text':
    case 'note':
      return { kind, text: text(event.text) }
    case 'tool_use':
      return { kind, text: text(event.summary) }
    case 'tool_result':
      return { kind, text: event.status === 'error' ? 'The tool failed.' : 'The tool finished.' }
    case 'permission_denial':
      return { kind, text: `Denied: ${text(event.summary)}` }
    default:
      return null
  }
}

export type OutlineSource = {
  key: string
  type: string
  detail: string | null
  branches: { name: string; steps: OutlineSource[] }[]
}

/** A line of the Step outline: a Step, or the name of a Condition's branch. */
export type OutlineRow = {
  depth: number
  key: string
  type: string
  detail: string | null
  /** Set on the line that names a branch. */
  branch?: string
}

/** The Steps in order, each Condition followed by its branches, a level deeper each. */
export function outlineRows(steps: OutlineSource[], depth = 0): OutlineRow[] {
  return steps.flatMap((step) => [
    { depth, key: step.key, type: step.type, detail: step.detail },
    ...step.branches.flatMap((branch) => [
      { depth: depth + 1, key: step.key, type: 'branch', detail: null, branch: branch.name },
      ...outlineRows(branch.steps, depth + 2),
    ]),
  ])
}

const UNFINISHED_RUN_STATES = ['queued', 'running', 'at_gate', 'at_join', 'asking']

/** Whether a Run is Queued, Running, At a Gate, At a Join or Asking, which is what can be Cancelled. */
export const isUnfinished = (state: string) => UNFINISHED_RUN_STATES.includes(state)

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

type StepSource = { key: string; state: string; type?: string; skip_reason?: string | null }

/**
 * Whether the Run page shows a Skipped step: only a Merge step that says why it was Skipped, as
 * the user needs to know that nothing was merged. Any other Skipped step was passed by a Condition.
 */
const skippedWithReason = (step: StepSource) =>
  step.state === 'skipped' && step.type === 'merge' && !!step.skip_reason

/**
 * The Steps the Run reached, in order: one a Condition passed by (Skipped) was not reached. A
 * Merge step that skipped itself with a reason was reached, and is kept.
 */
export function reachedSteps<T extends StepSource>(steps: T[]): T[] {
  return steps.filter((step) => step.state !== 'skipped' || skippedWithReason(step))
}

/**
 * The Steps of the Workflow the Run did not reach, in the order of its file: those on a branch a
 * Condition did not take, and those a Run that ended early never came to. The Run page shows them
 * only when asked.
 */
export function stepsNotReached(steps: StepSource[], outline: OutlineSource[]): OutlineRow[] {
  const reached = new Set(reachedSteps(steps).map((step) => step.key))
  return outlineRows(outline).filter((row) => row.branch === undefined && !reached.has(row.key))
}

type DockStep = {
  key: string
  type: string
  state: string
  output?: unknown
  failure_reason?: string | null
  failure_message?: string | null
  attempts: {
    number: number
    agent?: string
    limits: { [key: string]: unknown }
    reset?: string | null
    answer?: string | null
  }[]
}

/**
 * The limits a Retry of the Step starts from: those of its last Attempt. None where it has no
 * Attempt, or none since the last one was answered, as the file's then apply.
 */
export function retryBaseLimits(step: DockStep | undefined): { [key: string]: unknown } {
  const last = step?.attempts.at(-1)
  return last && last.answer == null ? last.limits : {}
}

/**
 * What the pinned dock of a Failed or Cancelled Run shows. The fields are the limits as text to
 * edit.
 */
export type FailureDock = {
  /** How the Run ended, in words. */
  outcome: 'Failed' | 'Cancelled'
  stepKey: string
  reason: string
  /** When the Plan limit that stopped the Step resets, as UTC text; null for any other failure. */
  planLimitReset: string | null
  /** Which of the fields the Step's Agent takes, in order. */
  names: (keyof LimitFields)[]
  fields: LimitFields
}

export type RaisedLimits = { minutes?: number; usd?: number; turns?: number; tokens?: number }

export type LimitFields = { minutes: string; usd: string; turns: string; tokens: string }

/** The limits an Agent takes, as the dock offers them to raise: Codex counts tokens, not spend. */
export function limitNames(agent: string | undefined): (keyof LimitFields)[] {
  return agent === 'codex' ? ['minutes', 'tokens'] : ['minutes', 'usd', 'turns']
}

const asField = (value: unknown) => (typeof value === 'number' ? String(value) : '')

/** Whether a Step ended after a Join that was passed: its Child Runs' work is combined or counted. */
function endedAfterJoin(steps: DockStep[], step: DockStep): boolean {
  const at = steps.indexOf(step)
  return steps.slice(0, at).some((s) => s.type === 'join' && s.state === 'succeeded')
}

/**
 * What is pinned at the bottom of the Run page of a Run that Failed or was Cancelled: the reason
 * (for a Cancelled one, who cancelled it), the Step to Retry from, the one where it ended, and the
 * limits its last Attempt ran under, to raise. Null for any other Run, and for one with no Step
 * that ended with it (one Cancelled before it reached a Step, or Given up), for a Cancelled Run
 * that has begun Child Runs and ended before its Join, for a Cancelled Child Run, and for a
 * Failed or Cancelled Run whose Task has a later Run, none of which can be retried. A Step that
 * has no Attempt (a Gate, a Condition, a Notify or an Issue step, or an Agent step that never
 * began) has no limits to raise, nor has one whose Answer began none.
 */
export function failureDock(run: {
  state: string
  cancelled_by: string | null
  dropped_blocker_id?: number | null
  dropped_blocker_title?: string | null
  parent: { run_id: number; state: string } | null
  children: unknown[]
  superseded: boolean
  steps: DockStep[]
}, parentRetryOffered = false): FailureDock | null {
  if (run.state !== 'failed' && run.state !== 'cancelled') return null
  // A Failed Child Run whose Parent has ended is not retried on its own, as the backend refuses it.
  if (failedWithEndedParent(run)) return null
  // A Run with a later Run of its Task is not retried, as the backend refuses it.
  if (run.superseded) return null
  const step = run.steps.find((s) => s.state === run.state)
  if (!step) return null
  // A Merge step Cancelled after its merge was made: the Task is finished at the next Sync.
  // Only a merge has an entry for its commit, as `mergeView` takes it, null where GitHub could not
  // be read back.
  if (run.state === 'cancelled' && step.type === 'merge' && step.output && 'merge_commit' in (step.output as object)) {
    return null
  }
  // As the backend: not yet retried when Cancelled at the Track Gate, as a Child Run or with Child
  // Runs begun.
  if (run.state === 'cancelled' && step.key === 'cdeck:track') return null
  if (
    run.state === 'cancelled' &&
    ((step.type === 'join' && !parentRetryOffered) ||
      run.parent !== null ||
      (run.children.length > 0 &&
        !(parentRetryOffered && step.type === 'join') &&
        !endedAfterJoin(run.steps, step)))
  ) {
    return null
  }
  const last = retryBaseLimits(step)
  const stopped = run.state === 'failed' && step.failure_reason === 'stopped_by_plan_limit'
  const planLimitReset = stopped ? (step.attempts.at(-1)?.reset ?? null) : null
  const failure = stopped
    ? `Stopped by Plan limit. ${
        planLimitReset
          ? `The limit resets ${new Date(planLimitReset).toLocaleString()}.`
          : 'When the limit resets is not known.'
      }`
    : step.failure_message || (step.failure_reason ? reasonWords(step.failure_reason) : 'The Run failed.')
  return {
    outcome: run.state === 'failed' ? 'Failed' : 'Cancelled',
    stepKey: step.key,
    reason: cancelledNote(run) ?? failure,
    planLimitReset,
    // A Retry of a Combine step merges anew, and the limits it raises hold for each Attempt of it:
    // a Combine step that no Agent has been at work for has none to raise.
    names:
      step.type === 'combine' && step.attempts.length === 0
        ? []
        : limitNames(step.attempts.at(-1)?.agent),
    fields: {
      minutes: asField(last.minutes),
      usd: asField(last.usd),
      turns: asField(last.turns),
      tokens: asField(last.tokens),
    },
  }
}

/**
 * The limits a Retry sends: only those the user changed from what the last Attempt had, each a
 * positive number, turns a whole one. Or the first thing wrong, in words.
 */
export function limitsToSend(
  fields: LimitFields,
  current: { [key: string]: unknown },
): { limits: RaisedLimits; error?: undefined } | { limits?: undefined; error: string } {
  const limits: RaisedLimits = {}
  for (const name of ['minutes', 'usd', 'turns', 'tokens'] as const) {
    const text = fields[name].trim()
    if (text === asField(current[name])) continue
    if (text === '') continue // a limit cannot be taken away, only raised
    const value = Number(text)
    const whole = name === 'turns' || name === 'tokens'
    if (!Number.isFinite(value) || value <= 0 || (whole && !Number.isInteger(value))) {
      return {
        error: whole ? `${name} must be a whole number above 0.` : `${name} must be a number above 0.`,
      }
    }
    limits[name] = value
  }
  return { limits }
}

/** What cdeck itself shows at a Gate that a Delegate step names, besides the Gate's message. */
export type DelegationSource = {
  workflow_name: string
  items: { title: string; body: string }[]
  problem: string | null
}

export type DelegationView = {
  /** Said whatever the Gate's message says: your Answer begins these Runs. */
  heading: string
  items: { title: string; body: string }[]
  problem: string | null
}

/** What is pinned at the bottom of the Run page of a Run At a Gate. */
export type GateDock = {
  stepKey: string
  message: string
  answers: string[]
  /** What each Answer will do, as the server says; null where it says nothing of one. */
  effects: { answer: string; effect: string | null }[]
  /** The Track, the Workflow and its Gate count, where the server says. */
  about: { track: string | null; workflow: string; gateCount: number } | null
  delegations: DelegationView[]
  /** Set at the Gate cdeck adds to a Track change that needs your go. */
  trackChange: TrackChangeView | null
  /** What an Agent resolved at the Gate cdeck adds after a Combine step; null at any other. */
  resolutions: components['schemas']['ResolutionsRead'] | null
}

/** What the Gate for a Track change is told. The reason is text from an Agent. */
export type TrackChangeSource = {
  from_track: string | null
  to_track: string
  reason: string
  workflow_name: string | null
}

export type TrackChangeView = {
  change: string
  /** The Agent's reason: untrusted text, shown as such. */
  reason: string
  workflow: string
}

export function trackChangeView(source: TrackChangeSource): TrackChangeView {
  return {
    change: `${source.from_track ?? 'untriaged'} → ${source.to_track}`,
    reason: source.reason,
    workflow: source.workflow_name ?? 'none: no Workflow can run for it',
  }
}

/** The Gate a Run waits at, to ask, or null for a Run that is not At a Gate. */
export function gateDock(run: {
  state: string
  gate: {
    step_key: string
    message: string
    answers: string[]
    effects?: { answer: string; effect: string | null }[]
    track?: string | null
    workflow_name?: string
    workflow_gate_count?: number
    delegations?: DelegationSource[]
    track_change?: TrackChangeSource | null
    resolutions?: components['schemas']['ResolutionsRead'] | null
  } | null
}): GateDock | null {
  if (run.state !== 'at_gate' || !run.gate) return null
  return {
    stepKey: run.gate.step_key,
    message: run.gate.message,
    answers: run.gate.answers,
    effects: run.gate.effects ?? [],
    about:
      run.gate.workflow_name === undefined
        ? null
        : {
            track: run.gate.track ?? null,
            workflow: run.gate.workflow_name,
            gateCount: run.gate.workflow_gate_count ?? 0,
          },
    trackChange: run.gate.track_change ? trackChangeView(run.gate.track_change) : null,
    resolutions: run.gate.resolutions ?? null,
    delegations: (run.gate.delegations ?? []).map((d) => ({
      heading:
        `Your Answer begins a Child Run of ${d.workflow_name} on each of the ` +
        `${d.items.length} Child Tasks below, which cdeck makes as follows.`,
      items: d.items,
      problem: d.problem,
    })),
  }
}

type LinkSource = {
  run_id: number
  task_title: string
  workflow_name: string
  state: string
}

/** What the Run page says of a Combine step that Completed: the branch and what it holds. */
export type CombineView = { branch: string; combined: string[]; leftOut: string[] }

type OutputSource = {
  type: string
  state?: string
  output?: { [key: string]: unknown } | null
  checks_wait_started_at?: string | null
}

type CombineEntry = { issue_number?: number | null; task_id?: number | null; title?: string }

/** A Linked Task as `#12 title`, a Local one as `T-3 title`, as the Combine step's own text says. */
export const combineLine = (c: CombineEntry) => {
  const number =
    c.issue_number != null ? `#${c.issue_number}` : c.task_id != null ? taskNumber(c.task_id) : ''
  return `${number} ${c.title ?? ''}`.trim()
}

/**
 * The branch a Combine step merged onto, the Child Tasks it combined and the ones it left out, each
 * as `#number title`, or `T-id title` for a Local Task; null for any other step, and for a Combine step with no result yet.
 */
export function combineView(step: OutputSource): CombineView | null {
  const output = step.output
  if (step.type !== 'combine' || !output || typeof output.branch !== 'string') return null
  const lines = (list: unknown) => (Array.isArray(list) ? list.map(combineLine) : [])
  return {
    branch: output.branch,
    combined: lines(output.combined),
    leftOut: lines(output.left_out),
  }
}

type ResolutionEntry = CombineEntry & { files?: string[]; other_files?: string[] }

/** The Conflicts an Agent resolved in a Combine step, a line each; none for any other step. */
export function resolvedLines(step: OutputSource): string[] {
  const resolved = step.type === 'combine' ? step.output?.resolved : null
  if (!Array.isArray(resolved)) return []
  return resolved.map((entry: ResolutionEntry) => {
    const others = entry.other_files ?? []
    return (
      `${combineLine(entry)}: ${(entry.files ?? []).join(', ')}` +
      (others.length > 0 ? `; also changed ${others.join(', ')}` : '')
    )
  })
}

/** What the Run page calls a step: the kind it is, or for `cdeck:blockers` (and `cdeck:blockers:2` of a Retry), which cdeck adds, what it does. */
export const stepLabel = (step: { key: string; type: string }) =>
  step.type === 'blockers' || step.key.startsWith('cdeck:blockers') ? 'Merging blockers' : step.type

/** What an Attempt of a Combine step, or of the step that merges a Child Run's blockers, is for, in words; null for an Attempt of any other step. */
export const mergeLine = (merge: { child_branch: string; files: string[] } | null | undefined) =>
  merge ? `Resolves the Conflict of merging ${merge.child_branch}, in: ${merge.files.join(', ')}` : null

/** What the Run page says of a Merge step that merged: the Pull request, the commit and the method. */
export type MergeView = { pullRequest: string; commit: string; method: string }

/**
 * The Pull request a Merge step merged, the merge commit (short) and the method, in words; null
 * for any other step and for a Merge step that has merged nothing (Skipped, Failed, waiting).
 */
export function mergeView(step: OutputSource): MergeView | null {
  const output = step.output
  if (step.type !== 'merge' || !output || typeof output.pull_request !== 'string') return null
  // A step that waited for checks keeps the Pull request it was to merge, however it ended. Only a
  // merge has an entry for its commit, which is null where GitHub could not be read back.
  if (!('merge_commit' in output)) return null
  const commit = typeof output.merge_commit === 'string' ? output.merge_commit.slice(0, 7) : ''
  const method = typeof output.method === 'string' ? output.method : ''
  return { pullRequest: output.pull_request, commit, method: methodWords(method) }
}

/**
 * What the Run page says of a Merge step that waits for the checks of the commit it will merge:
 * that it waits and since when, or null for any other step and for one that does not wait.
 */
export function checksWaitLine(
  step: OutputSource,
  formatTime: (utc: string) => string = localTime,
): string | null {
  if (step.type !== 'merge' || step.state !== 'running' || !step.checks_wait_started_at) return null
  return `waiting for checks since ${formatTime(step.checks_wait_started_at)}`
}

/** The number of a Pull request from its URL (`.../pull/12`), or the URL itself if it has none. */
export const pullRequestName = (url: string) => {
  const found = /\/pull\/(\d+)/.exec(url)
  return found ? `Pull request #${found[1]}` : 'Pull request'
}

/** What the Dispatch sheet says when the Run may merge without the user, or null. */
export const mergeApprovalLine = (sheet: { merges_without_you?: boolean }): string | null =>
  sheet.merges_without_you
    ? 'This Run may merge its Pull request without you. Dispatching it approves that.'
    : null

/** What a Run says of the Runs it is linked to: its Parent Run, its Approval and its Child Runs. */
export type RunLinks = {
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

/**
 * What an Answer sends: the answer picked from those the Gate offers, and the note trimmed, or
 * null if left empty. Or what is wrong, in words.
 */
export function answerToSend(
  picked: string | null,
  note: string,
  offered: string[],
): { answer: string; note: string | null; error?: undefined } | { error: string } {
  if (picked === null || !offered.includes(picked)) return { error: 'Pick one of the answers.' }
  return { answer: picked, note: note.trim() || null }
}

/** The most characters an Answer to an Asking Run holds. */
export const ANSWER_MAX_LENGTH = 10_000

/** What is pinned at the bottom of the Run page of an Asking Run. */
export type AskingDock = {
  stepKey: string
  attemptId: number
  questions: string
  /** Whether **Carry on without answering** fails the Step instead of letting it succeed. */
  carryOnFails: boolean
}

/**
 * The round an Attempt began by asking, as the Run page shows it with that Attempt: its questions,
 * and the Answer if it was given one. Null for an Attempt that did not ask.
 */
export function attemptRound(attempt: { questions: string | null; answer: string | null }) {
  const { questions, answer } = attempt
  return questions === null ? null : { questions, answer }
}

/** What an Attempt is called: a Verify round by its number and the rounds there are. */
export function attemptLabel(attempt: {
  number: number
  verify_round?: { number: number; rounds: number } | null
}) {
  const round = attempt.verify_round
  return round ? `Verify round ${round.number} of ${round.rounds}` : `Attempt ${attempt.number}`
}

/** What the Run page says of the verifying that followed an Attempt. */
export type VerifyView =
  | { passed: true; line: string }
  | {
      passed: false
      line: string
      commands: { run: string; ended: string; output: string }[]
      uncommitted: string[]
    }

type Verification = components['schemas']['VerificationRead']

/** How a failed Verify command ended, and where it ran if not at the Worktree's top. */
function commandEnd({ exit_code, timed_out, dir }: Verification['commands'][number]) {
  const ended = timed_out ? 'timed out' : exit_code === null ? 'no exit code' : `exit code ${exit_code}`
  return dir === '.' ? ended : `${ended} · in ${dir}`
}

/** Null where no Verify commands were run, and while they run. */
export function verifyView(verification: Verification | null | undefined): VerifyView | null {
  if (!verification) return null
  const { passed, commands, uncommitted } = verification
  if (passed) {
    const count = commands.length === 1 ? '1 command' : `${commands.length} commands`
    return { passed, line: `Verified: ${count} passed` }
  }
  const failed = commands.filter((command) => command.exit_code !== 0)
  const named = failed.map((command) => command.run)
  if (uncommitted.length > 0) named.push('uncommitted files')
  return {
    passed,
    line: `Verify failed: ${named.join(', ')}`,
    commands: failed.map((command) => ({
      run: command.run,
      ended: commandEnd(command),
      output: command.output.trimEnd(),
    })),
    uncommitted,
  }
}

const REASON_WORDS: Record<string, string> = {
  verify_failed: 'A Verify command failed.',
  verify_unavailable: 'The Verify commands could not be run in a sandbox.',
}

/** A failure reason's code in words. */
export const reasonWords = (reason: string) => REASON_WORDS[reason] ?? reason.replaceAll('_', ' ')

/** The line of an Attempt's fold that says why it ended. */
export const endedBy = (reason: string) => REASON_WORDS[reason] ?? `Ended by: ${reasonWords(reason)}`

/** The questions a Run is Asking, or null for a Run that is not Asking. */
export function askingDock(run: {
  state: string
  asking: {
    step_key: string
    attempt_id: number
    questions: string
    carry_on_fails: boolean
  } | null
}): AskingDock | null {
  if (run.state !== 'asking' || !run.asking) return null
  const { step_key, attempt_id, questions, carry_on_fails } = run.asking
  return { stepKey: step_key, attemptId: attempt_id, questions, carryOnFails: carry_on_fails }
}

/**
 * What **Answer** sends: the text trimmed, and the round it answers. Null while there is no text,
 * when the button is disabled.
 */
export function answerReply(dock: AskingDock, text: string) {
  const trimmed = text.trim()
  if (!trimmed) return null
  return { attempt_id: dock.attemptId, choice: 'answer' as const, text: trimmed }
}

/** What the server puts before whatever was typed with **Go with recommended**. */
const RECOMMENDED_PREFIX = 'Go with recommended\n\n'

/**
 * What **Go with recommended** sends: the round it answers and whatever was typed, which may be
 * nothing. Null where the phrase and the text together would be too long for an Answer.
 */
export function recommendedReply(dock: AskingDock, text: string) {
  const round = { attempt_id: dock.attemptId, choice: 'recommended' as const }
  const trimmed = text.trim()
  if (!trimmed) return round
  if (RECOMMENDED_PREFIX.length + trimmed.length > ANSWER_MAX_LENGTH) return null
  return { ...round, text: trimmed }
}

/** Why **Go with recommended** is disabled, in words, or null where it is not. */
export function recommendedBlocked(dock: AskingDock, text: string): string | null {
  if (recommendedReply(dock, text)) return null
  const room = (ANSWER_MAX_LENGTH - RECOMMENDED_PREFIX.length).toLocaleString('en-US')
  return `To go with recommended, your text can be at most ${room} characters, as the phrase counts too.`
}

/**
 * What to show of a reply that was refused, whatever the Run, read afresh, now asks. `drafts` is
 * the text typed for each round, by the Attempt that asked: `kept` is that of the refused round
 * where its box is gone from the screen, and null where it is still there or nothing was typed.
 * Null where no reply was refused.
 */
export function refusedReply(
  dock: AskingDock | null,
  reply: { error: { message: string } | null; variables?: { attempt_id: number } },
  drafts: Record<number, string>,
): { message: string; kept: string | null } | null {
  if (!reply.error || !reply.variables) return null
  const round = reply.variables.attempt_id
  const kept = dock?.attemptId === round ? null : drafts[round]
  return { message: reply.error.message, kept: kept?.trim() ? kept : null }
}

/** What **Carry on without answering** sends: the round it leaves unanswered. */
export function carryOnReply(dock: AskingDock) {
  return { attempt_id: dock.attemptId, choice: 'carry_on' as const }
}

/**
 * What the page says at **Carry on without answering** where it fails the Step, or null where the
 * Step succeeds, as an Agent step does.
 */
export function carryOnWarning(dock: AskingDock): string | null {
  if (!dock.carryOnFails) return null
  return 'Carrying on without answering fails this step, as the Conflict stays unresolved. The branch goes back to where it was before the step, unless you have changed it since.'
}

type RefChangeSource = { ref: string; old: string | null; new: string | null }

/** One ref's change as the dock lists it: what happened to it, and its old and new value. */
export type RefChangeLine = {
  ref: string
  kind: 'created' | 'deleted' | 'moved'
  old: string | null
  new: string | null
}

/** What Accept shows: the Step it carries the Run past and each ref that changed. */
export type AcceptOffer = { stepKey: string; changes: RefChangeLine[]; note: string | null }

/**
 * Accept is offered only for a Run whose Step failed solely because branches or tags changed (the
 * reason `refs_changed`): not for a change of nested Agent configuration, nor for any other
 * failure. Whether it is, is the backend's to say (`can_accept`), as a Combine step's merges were
 * put back as it failed; `accept_note` is what it adds about Accepting. Null otherwise.
 */
export function acceptOffer(run: {
  state: string
  steps: {
    key: string
    type?: string
    state: string
    failure_reason?: string | null
    ref_changes?: RefChangeSource[] | null
    can_accept?: boolean
    accept_note?: string | null
  }[]
}): AcceptOffer | null {
  if (run.state !== 'failed') return null
  const step = run.steps.find((s) => s.state === 'failed')
  if (!step || !step.can_accept) return null
  if (step.failure_reason !== 'refs_changed' || !step.ref_changes?.length) return null
  return {
    stepKey: step.key,
    note: step.accept_note ?? null,
    changes: step.ref_changes.map((change) => ({
      ref: change.ref,
      kind: change.old === null ? 'created' : change.new === null ? 'deleted' : 'moved',
      old: change.old,
      new: change.new,
    })),
  }
}

/** The notice for a Run that reached a step that changes files, or null for one that did not. */
export function reviewNotice(run: { reached_file_changing_step: boolean }): string | null {
  return run.reached_file_changing_step
    ? "Review this Run's code like a stranger's pull request: an Agent that read an Issue wrote it."
    : null
}

/**
 * Whether an Attempt's conversation can be Resumed in a Session: only once its Run has ended, for
 * an Attempt that has a conversation id and did not run on a local Backend.
 */
export const canResumeAttempt = (
  runState: string,
  attempt: { backend?: string | null; conversation_id?: string | null },
) => !isUnfinished(runState) && !attempt.backend && !!attempt.conversation_id

/** The question asked before an Attempt's conversation is Resumed in a Session. */
export function resumeConfirmation(
  taskTitle: string,
  attemptNumber: number,
  agentName: string,
): string {
  return (
    `Resume the conversation of Attempt ${attemptNumber} in a Session? "${taskTitle}" moves into ` +
    `Now and ${agentName} opens in its directory. What you do there is yours, not the Workflow's.`
  )
}
