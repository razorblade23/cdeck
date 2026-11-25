import { useEffect, useState } from 'react'
import type { Task } from './api'

type SessionState = NonNullable<Task['session_state']>

const STATES: Record<SessionState, { label: string; color: string }> = {
  working: { label: 'Working', color: 'royalblue' },
  ready: { label: 'Ready', color: 'seagreen' },
}

// How often a duration on screen is brought up to date. It shows whole minutes, so it is never
// further behind than this.
const TICK_MS = 5_000

/**
 * What a live Session is doing: its Session state and how long that has lasted, or just that it is
 * running while it has reported nothing.
 */
export function SessionStateMarker({ task }: { task: Task }) {
  const { session_state: state, session_state_since: since } = task
  if (!state || !since) return <strong style={{ color: 'seagreen' }}>● Running</strong>
  const { label, color } = STATES[state]
  return (
    <strong style={{ color }}>
      ● {label} · <Elapsed since={since} />
    </strong>
  )
}

/** The time passed since a moment, which advances on screen by itself. */
function Elapsed({ since }: { since: string }) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), TICK_MS)
    return () => window.clearInterval(timer)
  }, [])
  // `now` can lie before a state that has just begun, as can this device's clock.
  return <time dateTime={since}>{duration(now - Date.parse(since))}</time>
}

function duration(milliseconds: number): string {
  const minutes = Math.floor(milliseconds / 60_000)
  if (minutes < 1) return '<1 min'
  if (minutes < 60) return `${minutes} min`
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return `${hours} h ${minutes % 60} min`
  return `${Math.floor(hours / 24)} d ${hours % 24} h`
}
