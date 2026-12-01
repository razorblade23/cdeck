import type { Task } from './api'
import { Elapsed } from './Elapsed'

type SessionState = NonNullable<Task['session_state']>

const LABELS: Record<SessionState, string> = {
  working: 'Working',
  needs_input: 'Needs input',
  ready: 'Ready',
}

/**
 * What a live Session is doing: its Session state and how long that has lasted, or just that it is
 * running while it has reported nothing. Each has its colour in index.css, by `data-state`.
 */
export function SessionStateMarker({
  session,
}: {
  /** What reports the Session: its Task, or its entry in the list of live Sessions. */
  session: Pick<Task, 'session_state' | 'session_state_since'>
}) {
  const { session_state: state, session_state_since: since } = session
  if (!state || !since) {
    return (
      <strong className="session-state" data-state="running">
        ● Running
      </strong>
    )
  }
  return (
    <strong className="session-state" data-state={state}>
      ● {LABELS[state]} · <Elapsed since={since} />
    </strong>
  )
}
