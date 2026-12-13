import type { CSSProperties } from 'react'
import { agentName } from '../agents/agents'
import { useAgents } from '../agents/api'
import { useLiveSessions } from '../tasks/api'
import { useNow } from '../useNow'
import { resetText, usageFigures, usageModel } from './figures'

/**
 * The model and how much is used of the context of the Task's Session, if it has a live one, and
 * of the plan limits, each Agent's apart, for a bar, centred and with a divider between the items.
 * A limit's title says when it resets. Nothing at all while none of it is known. A limit goes as
 * its reset time passes.
 */
export function UsageReadout({ taskId, style }: { taskId?: number; style?: CSSProperties }) {
  const sessions = useLiveSessions().data?.list
  const now = useNow()
  const agents = useAgents().data
  const figures = usageFigures(sessions ?? [], taskId, now, (key) => agentName(agents, key))
  const model = usageModel(sessions ?? [], taskId)
  const items: { key: string; text: string; title?: string }[] = [
    ...(model ? [{ key: 'model', text: model }] : []),
    ...figures.map(({ label, percentage, resetsAt }) => ({
      key: label,
      text: `${label} ${percentage}%`,
      title: resetsAt ? `Resets ${resetText(resetsAt, now)}` : undefined,
    })),
  ]
  if (items.length === 0) return null
  return (
    <div
      role="group"
      aria-label="Usage"
      className="usage-readout"
      style={{
        display: 'flex',
        flexWrap: 'wrap',
        justifyContent: 'center',
        rowGap: '0.1rem',
        fontSize: '0.85rem',
        ...style,
      }}
    >
      {items.map(({ key, text, title }, index) => (
        <span
          key={key}
          title={title}
          style={{
            whiteSpace: 'nowrap',
            // A divider after every item but the last, so none is left stray; the gap is
            // either side of it, and a wrapped line just ends with one.
            paddingInline: '0.4rem',
            borderRight:
              index < items.length - 1
                ? '1px solid color-mix(in srgb, currentColor 35%, transparent)'
                : undefined,
          }}
        >
          {text}
        </span>
      ))}
    </div>
  )
}
