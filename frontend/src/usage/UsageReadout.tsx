import type { CSSProperties, ReactNode } from 'react'
import { agentName } from '../agents/agents'
import { useAgents } from '../agents/api'
import { useLiveSessions } from '../tasks/api'
import { useNow } from '../useNow'
import type { TerminalBarRoom } from '../panes'
import { resetText, sameAgentSessions, usageFigures, usageModel } from './figures'

type Item = { key: string; content: ReactNode; title?: string }

/**
 * The model and how much is used of the context of the Task's Session, if it has a live one, and
 * of the plan limits, each Agent's apart, for a bar, centred and with a divider between the items.
 * A limit's title says when it resets. Nothing at all while none of it is known and there is no
 * `leading` item, which comes first, as the Session state does in the phone layout. A limit goes
 * as its reset time passes.
 *
 * `compact` is for the phone layout: smaller, with short labels (Ctx, 5h, Wk) that assistive
 * technology hears in full, and wrapping onto another line only when it must.
 *
 * `room` leaves out what the Terminal page's bar has no room for beside the title.
 */
export function UsageReadout({
  taskId,
  style,
  compact = false,
  leading,
  room = 'all',
}: {
  taskId?: number
  style?: CSSProperties
  compact?: boolean
  leading?: ReactNode
  room?: TerminalBarRoom
}) {
  const live = useLiveSessions().data?.list ?? []
  const sessions = room === 'all' ? live : sameAgentSessions(live, taskId)
  const now = useNow()
  const agents = useAgents().data
  const nameOf = (key: string) => agentName(agents, key)
  const withLimits = room === 'all' || room === 'icons'
  const figures = usageFigures(sessions, taskId, now, nameOf, compact).filter(
    ({ resetsAt }) => withLimits || !resetsAt,
  )
  // The same figures in full, in the same order, for what the short labels stand for.
  const full = compact ? usageFigures(sessions, taskId, now, nameOf) : figures
  const model = room === 'no-model' ? undefined : usageModel(sessions, taskId)
  const items: Item[] = [
    ...(leading ? [{ key: 'leading', content: leading }] : []),
    ...(model ? [{ key: 'model', content: model }] : []),
    ...figures.map(({ label, percentage, resetsAt }, index) => ({
      key: `figure-${index}`,
      content: compact ? (
        <>
          <span aria-hidden="true">
            {label} {percentage}%
          </span>
          <span className="sr-only">
            {full[index].label} {percentage}%
          </span>
        </>
      ) : (
        `${label} ${percentage}%`
      ),
      title: resetsAt ? `Resets ${resetText(resetsAt, now)}` : undefined,
    })),
  ]
  if (items.length === 0) return null
  return (
    <div
      role="group"
      aria-label="Usage"
      className="usage-readout"
      data-compact={compact || undefined}
      style={{
        display: 'flex',
        flexWrap: 'wrap',
        justifyContent: 'center',
        alignItems: compact ? 'center' : undefined,
        rowGap: '0.1rem',
        fontSize: compact ? '0.75rem' : '0.85rem',
        ...style,
      }}
    >
      {items.map(({ key, content, title }, index) => (
        <span
          key={key}
          title={title}
          style={{
            whiteSpace: 'nowrap',
            // A divider after every item but the last, so none is left stray; the gap is
            // either side of it, and a wrapped line just ends with one.
            paddingInline: compact ? '0.3rem' : '0.4rem',
            borderRight:
              index < items.length - 1
                ? '1px solid color-mix(in srgb, currentColor 35%, transparent)'
                : undefined,
          }}
        >
          {content}
        </span>
      ))}
    </div>
  )
}
