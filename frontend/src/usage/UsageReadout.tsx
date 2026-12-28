import type { CSSProperties, ReactNode } from 'react'
import { agentName } from '../agents/agents'
import { useAgents } from '../agents/api'
import { useLiveSessions } from '../tasks/api'
import { useNow } from '../useNow'
import type { LimitsShown } from '../panes'
import { resetText, usageFigures, usageModel } from './figures'

type Item = { key: string; content: ReactNode; title?: string; pressed?: boolean }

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
 * `limits` and `withModel` leave out what a bar has no room for.
 *
 * `beside` goes beside the Context figure, or where that would be while it is unknown. With
 * `contextFull` that figure is amber, and assistive technology hears why.
 */
export function UsageReadout({
  taskId,
  style,
  compact = false,
  leading,
  limits = 'all',
  withModel = true,
  contextFull = false,
  beside,
}: {
  taskId?: number
  style?: CSSProperties
  compact?: boolean
  leading?: ReactNode
  limits?: LimitsShown
  withModel?: boolean
  contextFull?: boolean
  beside?: ReactNode
}) {
  const sessions = useLiveSessions().data?.list ?? []
  const now = useNow()
  const agents = useAgents().data
  const nameOf = (key: string) => agentName(agents, key)
  const figures = usageFigures(sessions, taskId, now, nameOf, compact, limits)
  // The same figures in full, in the same order, for what the short labels stand for.
  const inFull = compact ? usageFigures(sessions, taskId, now, nameOf, false, limits) : figures
  // The Context figure, if known, comes first of them.
  const hasContext = sessions.find((s) => s.task_id === taskId)?.usage?.context_percentage != null
  const model = withModel ? usageModel(sessions, taskId) : undefined
  const items: Item[] = [
    ...(leading ? [{ key: 'leading', content: leading }] : []),
    ...(model ? [{ key: 'model', content: model }] : []),
    ...(beside && !hasContext ? [{ key: 'beside', content: beside, pressed: true }] : []),
    ...figures.map(({ label, percentage, resetsAt }, index) => {
      const content = compact ? (
        <>
          <span aria-hidden="true">
            {label} {percentage}%
          </span>
          <span className="sr-only">
            {inFull[index].label} {percentage}%
          </span>
        </>
      ) : (
        `${label} ${percentage}%`
      )
      const context = hasContext && index === 0
      return {
        key: `figure-${index}`,
        content: context ? (
          <span className="usage-context">
            <span data-full={contextFull || undefined}>
              {content}
              {contextFull && <span className="sr-only">, Context is getting full</span>}
            </span>
            {beside}
          </span>
        ) : (
          content
        ),
        pressed: context && !!beside,
        title: resetsAt ? `Resets ${resetText(resetsAt, now)}` : undefined,
      }
    }),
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
        alignItems: compact || beside ? 'center' : undefined,
        rowGap: '0.1rem',
        fontSize: compact ? '0.75rem' : '0.85rem',
        ...style,
      }}
    >
      {items.map(({ key, content, title, pressed }, index) => (
        <span
          key={key}
          title={title}
          style={{
            whiteSpace: 'nowrap',
            // A divider after every item but the last, so none is left stray; the gap is
            // either side of it, and a wrapped line just ends with one.
            paddingInline: compact ? '0.3rem' : '0.4rem',
            // None by a button: it would be as tall as that, unlike the others, and the button's
            // own room parts it from what follows.
            borderRight:
              index < items.length - 1 && !pressed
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
