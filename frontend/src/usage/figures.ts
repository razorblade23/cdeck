import type { components } from '../api/schema.d.ts'

type LiveSession = components['schemas']['LiveSessionRead']

/** What is read of a live Session to say how much is used. */
export type SessionUsage = Pick<LiveSession, 'task_id' | 'usage'> & {
  agent?: string
}

export type Figure = { label: string; percentage: number }

const LIMITS = [
  { key: 'five_hour', label: '5h' },
  { key: 'seven_day', label: 'Week' },
] as const

/** The Agent a Session with no key of its own is taken to run: what older responses meant. */
const FALLBACK_AGENT = 'claude-code'

/**
 * The figures to show at `now`, in epoch milliseconds, beside the Task `taskId`: the context use
 * of its live Session, and each plan limit. The limits are the account's for each Agent, which
 * has its own, as the latest report of any live Session of that Agent has it; where more than one
 * Agent has figures to show, each limit is named by its Agent (`agentName`), the Task's own
 * Session's Agent first. A limit past its reset time is left out, as is anything unknown.
 */
export function usageFigures(
  sessions: SessionUsage[],
  taskId: number | undefined,
  now: number,
  agentName: (key: string) => string = (key) => key,
): Figure[] {
  const figures: Figure[] = []
  const own = sessions.find((s) => s.task_id === taskId)
  const context = own?.usage?.context_percentage
  if (context != null) figures.push({ label: 'Context', percentage: context })
  const ownAgent = own ? (own.agent ?? FALLBACK_AGENT) : undefined
  const agents = [...new Set(sessions.map((s) => s.agent ?? FALLBACK_AGENT))].sort(
    (a, b) => Number(b === ownAgent) - Number(a === ownAgent) || a.localeCompare(b),
  )
  const limits = agents.map((agent) => ({
    agent,
    found: limitsOf(sessions, agent, now),
  }))
  const shown = limits.filter(({ found }) => found.length > 0)
  for (const { agent, found } of shown) {
    for (const { label, percentage } of found) {
      figures.push({
        label: shown.length > 1 ? `${agentName(agent)} ${label}` : label,
        percentage,
      })
    }
  }
  return figures
}

/** Each plan limit of the Agent that the latest report of one of its live Sessions has. */
function limitsOf(sessions: SessionUsage[], agent: string, now: number): Figure[] {
  const found: Figure[] = []
  for (const { key, label } of LIMITS) {
    const [latest] = sessions
      .filter((s) => (s.agent ?? FALLBACK_AGENT) === agent)
      .flatMap((s) => s.usage?.[key] ?? [])
      .filter((limit) => Date.parse(limit.resets_at) > now)
      .sort((a, b) => Date.parse(b.reported_at) - Date.parse(a.reported_at))
    if (latest) found.push({ label, percentage: latest.used_percentage })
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
