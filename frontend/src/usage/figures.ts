import type { components } from '../api/schema.d.ts'

type LiveSession = components['schemas']['LiveSessionRead']

/** What is read of a live Session to say how much is used. */
export type SessionUsage = Pick<LiveSession, 'task_id' | 'usage'> & {
  agent?: string
}

/** A figure to show; a plan limit has the time it resets, an ISO timestamp. */
export type Figure = { label: string; percentage: number; resetsAt?: string }

const LIMITS = [
  { key: 'five_hour', label: '5h', short: '5h' },
  { key: 'seven_day', label: 'Week', short: 'Wk' },
] as const

/** The Agent a Session with no key of its own is taken to run: what older responses meant. */
const FALLBACK_AGENT = 'claude-code'

/**
 * The figures to show at `now`, in epoch milliseconds, beside the Task `taskId`: the context use
 * of its live Session, and each plan limit. The limits are the account's for each Agent, which
 * has its own, as the latest report of any live Session of that Agent has it; where more than one
 * Agent has figures to show, each limit is named by its Agent (`agentName`), the Task's own
 * Session's Agent first. A limit past its reset time is left out, as is anything unknown.
 *
 * With `short`, the labels are Ctx, 5h and Wk, and of the figures of each Agent, where more than
 * one has any, only its first carries its name.
 */
export function usageFigures(
  sessions: SessionUsage[],
  taskId: number | undefined,
  now: number,
  agentName: (key: string) => string = (key) => key,
  short = false,
): Figure[] {
  const figures: Figure[] = []
  const own = sessions.find((s) => s.task_id === taskId)
  const context = own?.usage?.context_percentage
  if (context != null) figures.push({ label: short ? 'Ctx' : 'Context', percentage: context })
  const ownAgent = own ? (own.agent ?? FALLBACK_AGENT) : undefined
  const agents = [...new Set(sessions.map((s) => s.agent ?? FALLBACK_AGENT))].sort(
    (a, b) => Number(b === ownAgent) - Number(a === ownAgent) || a.localeCompare(b),
  )
  const limits = agents.map((agent) => ({
    agent,
    found: limitsOf(sessions, agent, now, short),
  }))
  const shown = limits.filter(({ found }) => found.length > 0)
  for (const { agent, found } of shown) {
    found.forEach(({ label, percentage, resetsAt }, index) => {
      const named = shown.length > 1 && (!short || index === 0)
      figures.push({
        label: named ? `${agentName(agent)} ${label}` : label,
        percentage,
        resetsAt,
      })
    })
  }
  return figures
}

/** The Sessions of the same Agent as the Task's own, for its figures alone; all if it has none. */
export function sameAgentSessions(
  sessions: SessionUsage[],
  taskId: number | undefined,
): SessionUsage[] {
  const own = sessions.find((s) => s.task_id === taskId)
  if (!own) return sessions
  const agentOf = (s: SessionUsage) => s.agent ?? FALLBACK_AGENT
  return sessions.filter((s) => agentOf(s) === agentOf(own))
}

/** Each plan limit of the Agent that the latest report of one of its live Sessions has. */
function limitsOf(
  sessions: SessionUsage[],
  agent: string,
  now: number,
  short: boolean,
): Figure[] {
  const found: Figure[] = []
  for (const { key, label, short: shortLabel } of LIMITS) {
    const [latest] = sessions
      .filter((s) => (s.agent ?? FALLBACK_AGENT) === agent)
      .flatMap((s) => s.usage?.[key] ?? [])
      .filter((limit) => Date.parse(limit.resets_at) > now)
      .sort((a, b) => Date.parse(b.reported_at) - Date.parse(a.reported_at))
    if (latest) {
      found.push({
        label: short ? shortLabel : label,
        percentage: latest.used_percentage,
        resetsAt: latest.resets_at,
      })
    }
  }
  return found
}

/** The model the live Session of the Task `taskId` is using, if it has one and has reported it. */
export function usageModel(
  sessions: SessionUsage[],
  taskId: number | undefined,
): string | undefined {
  if (taskId === undefined) return undefined
  return sessions.find((s) => s.task_id === taskId)?.usage?.model || undefined
}

const DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']

/**
 * When a limit resets, in the viewer's time and compact: the time of day if that is today (at
 * `now`, epoch milliseconds), else with the day of the week.
 */
export function resetText(resetsAt: string, now: number): string {
  const reset = new Date(resetsAt)
  const pad = (n: number) => String(n).padStart(2, '0')
  const time = `${pad(reset.getHours())}:${pad(reset.getMinutes())}`
  const today = new Date(now)
  const sameDay =
    reset.getFullYear() === today.getFullYear() &&
    reset.getMonth() === today.getMonth() &&
    reset.getDate() === today.getDate()
  return sameDay ? time : `${DAYS[reset.getDay()]} ${time}`
}
