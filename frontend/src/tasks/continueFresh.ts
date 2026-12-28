import type { components } from '../api/schema.d.ts'

/** What is read of a live Session to show Continue fresh. */
export type ContinueFreshOf = {
  continue_fresh: components['schemas']['LiveSessionRead']['continue_fresh']
}

/** One of Continue fresh's buttons. */
type Action = {
  label: string
  disabled: boolean
  /** Why it can't be pressed; null if it can, or its label says so. */
  why: string | null
}

/** What to show of Continue fresh for a Task: its button, and the lines under it. */
export type ContinueFreshView = {
  /** Continue fresh, or what it is doing. Null without a live Session, or with `send` to press. */
  button: Action | null
  cancel: boolean
  /** Whether cdeck is at it, which the button says. */
  busy: boolean
  /** Sending the Note again, after a conversation was cleared and it didn't get through. */
  send: Action | null
  /** How the last one ended; null if there was none, or one is under way. */
  outcome: { text: string; failed: boolean } | null
}

export const PRESS_LABEL = 'Continue fresh'
export const SEND_LABEL = 'Send the Continuation Note'
export const WRITING_LABEL = 'Writing the handoff…'
export const ENDING_LABEL = 'Waiting for the turn to end…'
export const CLEARING_LABEL = 'Clearing the conversation…'
export const SENDING_LABEL = 'Sending the Note…'

const UNDER_WAY = {
  writing_handoff: WRITING_LABEL,
  ending_turn: ENDING_LABEL,
  clearing: CLEARING_LABEL,
  sending_note: SENDING_LABEL,
}

/** What the button reads while one is under way on the Session; null while none is. */
function underWayLabel(session: ContinueFreshOf): string | null {
  const state = session.continue_fresh.progress?.state
  return state && state in UNDER_WAY ? UNDER_WAY[state as keyof typeof UNDER_WAY] : null
}

/** Whether one is under way on the Session, from the handoff to the Note being sent. */
export function isWriting(session: ContinueFreshOf): boolean {
  return underWayLabel(session) !== null
}

const NOTHING = { button: null, cancel: false, busy: false, send: null, outcome: null }

/**
 * What to show for a Task whose live Session is `session`, undefined for none; null for nothing at
 * all. `wasWriting` is whether one was under way when the Task's Session was last seen: the server
 * lists no ended Session, so that is how a page knows what its end cut short.
 */
export function continueFreshView(
  session: ContinueFreshOf | undefined,
  wasWriting: boolean,
): ContinueFreshView | null {
  if (!session) {
    if (!wasWriting) return null
    const text = 'The Session ended before Continue fresh was finished.'
    return { ...NOTHING, outcome: { text, failed: true } }
  }
  const { available, refusal, progress } = session.continue_fresh
  if (refusal?.code === 'agent_unsupported') return null
  const underWay = underWayLabel(session)
  if (underWay !== null) {
    return {
      ...NOTHING,
      button: { label: underWay, disabled: true, why: null },
      cancel: progress?.state === 'writing_handoff' || progress?.state === 'ending_turn',
      busy: true,
    }
  }
  if (progress?.state === 'note_not_sent') {
    // What else would keep it from being pressed keeps the Note from being sent, too.
    const why = refusal && refusal.code !== 'note_not_sent' ? refusal.message : null
    return {
      ...NOTHING,
      send: { label: SEND_LABEL, disabled: why !== null, why },
      outcome: outcomeOf(progress),
    }
  }
  return {
    ...NOTHING,
    button: { label: PRESS_LABEL, disabled: !available, why: refusal?.message ?? null },
    outcome: outcomeOf(progress),
  }
}

function outcomeOf(
  progress: ContinueFreshOf['continue_fresh']['progress'],
): ContinueFreshView['outcome'] {
  if (progress?.state === 'done') {
    return { text: 'Continued from the Continuation Note.', failed: false }
  }
  if (!progress?.reason) return null
  return { text: progress.reason.message, failed: progress.reason.code !== 'cancelled' }
}
