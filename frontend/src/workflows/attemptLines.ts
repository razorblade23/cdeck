/** What the Run page says of an Attempt: its figures, its log, its Steering and its Verify round. */
// The `.ts` extension lets node's test runner load this file.
import type { components } from '../api/schema'
import { FAST_POLL_MS, SLOW_POLL_MS } from '../polling.ts'
import { formatDuration, minutesText, runningTime, usd, type RunningTime } from './runSummary.ts'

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

type LogLine = {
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

/**
 * How often an open log of an Attempt is read: its events are written without a change being
 * pushed, so often while it is running.
 */
export const logPollMs = (state: string) => (state === 'running' ? FAST_POLL_MS : SLOW_POLL_MS)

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
function activityAge(at: string | null | undefined, now: number): string {
  if (!at) return 'Activity line'
  const time = Date.parse(/(Z|[+-]\d\d:\d\d)$/.test(at) ? at : `${at}Z`)
  return `Updated ${formatDuration(Math.max(0, Math.floor((now - time) / 1000) * 1000))} ago`
}

export const localTime = (utc: string) => new Date(utc).toLocaleTimeString()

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
function describeEvent(event: { [key: string]: unknown }): LogLine | null {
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

/**
 * The round an Attempt began by asking, as the Run page shows it with that Attempt: its questions,
 * and the Answer if it was given one. Null for an Attempt that did not ask.
 */
export function attemptRound(attempt: { questions: string | null; answer: string | null }) {
  const { questions, answer } = attempt
  return questions === null ? null : { questions, answer }
}

/**
 * What an Attempt ran with: its local Backend, its model and its Thinking level, leaving out what
 * was left to the Agent. Null where all of it was.
 */
export function attemptRanWith(attempt: {
  backend?: string | null
  model?: string | null
  thinking?: string | null
}): string | null {
  const { backend, model, thinking } = attempt
  const parts = [backend, model, thinking && `Thinking level ${thinking}`].filter(Boolean)
  return parts.length > 0 ? parts.join(' · ') : null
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
type VerifyView =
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
  out_of_memory: 'The step ran out of memory.',
}

/** A failure reason's code in words. */
export const reasonWords = (reason: string) => REASON_WORDS[reason] ?? reason.replaceAll('_', ' ')

/** The line of an Attempt's fold that says why it ended. */
export const endedBy = (reason: string) => REASON_WORDS[reason] ?? `Ended by: ${reasonWords(reason)}`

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
