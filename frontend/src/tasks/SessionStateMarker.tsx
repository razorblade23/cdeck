import type { CSSProperties } from 'react'
import type { Task } from './api'
import { Elapsed } from './Elapsed'

type SessionState = NonNullable<Task['session_state']>

const STATES: Record<SessionState, { label: string; style: CSSProperties }> = {
  working: { label: 'Working', style: { color: 'royalblue' } },
  // Filled, unlike the others, so that stalled work catches the eye first.
  needs_input: {
    label: 'Needs input',
    style: {
      justifySelf: 'start',
      padding: '0.1em 0.5em',
      borderRadius: 4,
      color: 'white',
      background: '#b45309',
    },
  },
  ready: { label: 'Ready', style: { color: 'seagreen' } },
}

/**
 * What a live Session is doing: its Session state and how long that has lasted, or just that it is
 * running while it has reported nothing.
 */
export function SessionStateMarker({
  session,
}: {
  /** What reports the Session: its Task, or its entry in the list of live Sessions. */
  session: Pick<Task, 'session_state' | 'session_state_since'>
}) {
  const { session_state: state, session_state_since: since } = session
  if (!state || !since) return <strong className="state" data-state="running" style={{ color: 'seagreen' }}>● Running</strong>
  const { label, style } = STATES[state]
  return (
    <strong className="state" data-state={state} style={style}>
      ● {label} · <Elapsed since={since} />
    </strong>
  )
}
