import type { components } from '../api/schema.d.ts'

type LiveSession = components['schemas']['LiveSessionRead']

/** What is read of a live Session to say how much is used. */
export type SessionUsage = Pick<LiveSession, 'task_id' | 'usage'>

export type Figure = { label: string; percentage: number }

const LIMITS = [
  { key: 'five_hour', label: '5h' },
  { key: 'seven_day', label: 'Week' },
] as const

/**
 * The figures to show at `now`, in epoch milliseconds, beside the Task `taskId`: the context use
 * of its live Session, and each plan limit, which is the account's, as the latest report of any
 * live Session has it. A limit past its reset time is left out, as is anything unknown.
 */
export function usageFigures(
  sessions: SessionUsage[],
  taskId: number | undefined,
  now: number,
): Figure[] {
  const figures: Figure[] = []
  const context = sessions.find((s) => s.task_id === taskId)?.usage?.context_percentage
  if (context != null) figures.push({ label: 'Context', percentage: context })
  for (const { key, label } of LIMITS) {
    const [latest] = sessions
      .flatMap((s) => s.usage?.[key] ?? [])
      .filter((limit) => Date.parse(limit.resets_at) > now)
      .sort((a, b) => Date.parse(b.reported_at) - Date.parse(a.reported_at))
    if (latest) figures.push({ label, percentage: latest.used_percentage })
  }
  return figures
}

/** The model the live Session of the Task `taskId` is using, if it has one and has reported it. */
export function usageModel(
  sessions: SessionUsage[],
  taskId: number | undefined,
): string | undefined {
  if (taskId === undefined) return undefined
  return sessions.find((s) => s.task_id === taskId)?.usage?.model || undefined
}
