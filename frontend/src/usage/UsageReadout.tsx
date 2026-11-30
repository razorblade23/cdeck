import type { CSSProperties } from 'react'
import { useLiveSessions } from '../tasks/api'
import { useNow } from '../useNow'
import { usageFigures } from './figures'

/**
 * How much is used of the context of the Task's Session, if it has a live one, and of the plan
 * limits, for a bar. Nothing at all while none of it is known. A limit goes as its reset time
 * passes.
 */
export function UsageReadout({ taskId, style }: { taskId?: number; style?: CSSProperties }) {
  const sessions = useLiveSessions().data?.list
  const now = useNow()
  const figures = usageFigures(sessions ?? [], taskId, now)
  if (figures.length === 0) return null
  return (
    <div
      role="group"
      aria-label="Usage"
      style={{
        display: 'flex',
        flexWrap: 'wrap',
        columnGap: '0.75rem',
        fontSize: '0.85rem',
        ...style,
      }}
    >
      {figures.map(({ label, percentage }) => (
        <span key={label} style={{ whiteSpace: 'nowrap' }}>
          {label} {percentage}%
        </span>
      ))}
    </div>
  )
}
