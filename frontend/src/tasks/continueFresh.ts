import type { components } from '../api/schema.d.ts'

/** What is read of a live Session to show Continue fresh. */
export type ContinueFreshOf = {
  continue_fresh: components['schemas']['LiveSessionRead']['continue_fresh']
}

/** What to show of Continue fresh for a Task: its button, and the lines under it. */
export type ContinueFreshView = {
  button: {
    label: string
    disabled: boolean
    /** Why it can't be pressed; null if it can, or its label says so. */
    why: string | null
  } | null // null without a live Session
  cancel: boolean
  /** How the last one ended; null if there was none, or one is under way. */
  outcome: { text: string; failed: boolean } | null
}

/** Nothing is cleared yet, so the button must not say that it is. */
export const PRESS_LABEL = 'Write a Continuation Note'
export const WRITING_LABEL = 'Writing the handoff…'

/** Whether the Agent of the Session is writing a handoff for cdeck. */
export function isWriting(session: ContinueFreshOf): boolean {
  return session.continue_fresh.progress?.state === 'writing_handoff'
}

/**
 * What to show for a Task whose live Session is `session`, undefined for none; null for nothing at
 * all. `wasWriting` is whether a handoff was being written when the Task's Session was last seen:
 * the server lists no ended Session, so that is how a page knows what its end cut short.
 */
export function continueFreshView(
  session: ContinueFreshOf | undefined,
  wasWriting: boolean,
): ContinueFreshView | null {
  if (!session) {
    if (!wasWriting) return null
    const text = 'The Session ended while the handoff was being written.'
    return { button: null, cancel: false, outcome: { text, failed: true } }
  }
  const { available, refusal, progress } = session.continue_fresh
  if (refusal?.code === 'agent_unsupported') return null
  if (isWriting(session)) {
    return {
      button: { label: WRITING_LABEL, disabled: true, why: null },
      cancel: true,
      outcome: null,
    }
  }
  return {
    button: { label: PRESS_LABEL, disabled: !available, why: refusal?.message ?? null },
    cancel: false,
    outcome: outcomeOf(progress),
  }
}

function outcomeOf(
  progress: ContinueFreshOf['continue_fresh']['progress'],
): ContinueFreshView['outcome'] {
  if (progress?.state === 'note_saved') {
    return { text: 'Continuation Note saved.', failed: false }
  }
  if (!progress?.reason) return null
  return { text: progress.reason.message, failed: progress.reason.code !== 'cancelled' }
}
