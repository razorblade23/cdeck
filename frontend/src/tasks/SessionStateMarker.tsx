import type { Task } from './api'
import { Icon, type IconName } from '../icons'
import { Elapsed } from './Elapsed'

type SessionState = NonNullable<Task['session_state']>

const LABELS: Record<SessionState, string> = {
  working: 'Working',
  needs_input: 'Needs input',
  ready: 'Ready',
}

const ICONS: Record<SessionState | 'running', IconName> = {
  working: 'pulse',
  running: 'pulse',
  needs_input: 'needsInput',
  ready: 'check',
}

/**
 * What a live Session is doing: its Session state and how long that has lasted, or just that it is
 * running while it has reported nothing. Each has its colour in index.css, by `data-state`.
 * `compact` shows an icon for the state instead of its name, which is then left to assistive
 * technology and the title, then the time.
 */
export function SessionStateMarker({
  session,
  compact = false,
}: {
  /** What reports the Session: its Task, or its entry in the list of live Sessions. */
  session: Pick<Task, 'session_state' | 'session_state_since'>
  compact?: boolean
}) {
  const { session_state: state, session_state_since: since } = session
  const known = state && since ? state : null
  const label = known ? LABELS[known] : 'Running'
  if (compact) {
    return (
      <strong
        className="session-state"
        data-state={known ?? 'running'}
        data-compact
        title={label}
      >
        <Icon name={ICONS[known ?? 'running']} />
        <span className="sr-only">{label}</span>
        {known && since && <Elapsed since={since} />}
      </strong>
    )
  }
  if (!known || !since) {
    return (
      <strong className="session-state" data-state="running">
        ● Running
      </strong>
    )
  }
  return (
    <strong className="session-state" data-state={known}>
      ● {label} · <Elapsed since={since} />
    </strong>
  )
}
