/** What the pinned dock of an Asking Run shows, and what its replies send. */

/** The most characters an Answer to an Asking Run holds. */
export const ANSWER_MAX_LENGTH = 10_000

/** What is pinned at the bottom of the Run page of an Asking Run. */
export type AskingDock = {
  stepKey: string
  attemptId: number
  questions: string
  /** Whether **Carry on without answering** fails the Step instead of letting it succeed. */
  carryOnFails: boolean
}

/** The questions a Run is Asking, or null for a Run that is not Asking. */
export function askingDock(run: {
  state: string
  asking: {
    step_key: string
    attempt_id: number
    questions: string
    carry_on_fails: boolean
  } | null
}): AskingDock | null {
  if (run.state !== 'asking' || !run.asking) return null
  const { step_key, attempt_id, questions, carry_on_fails } = run.asking
  return { stepKey: step_key, attemptId: attempt_id, questions, carryOnFails: carry_on_fails }
}

/**
 * What **Answer** sends: the text trimmed, and the round it answers. Null while there is no text,
 * when the button is disabled.
 */
export function answerReply(dock: AskingDock, text: string) {
  const trimmed = text.trim()
  if (!trimmed) return null
  return { attempt_id: dock.attemptId, choice: 'answer' as const, text: trimmed }
}

/** What the server puts before whatever was typed with **Go with recommended**. */
const RECOMMENDED_PREFIX = 'Go with recommended\n\n'

/**
 * What **Go with recommended** sends: the round it answers and whatever was typed, which may be
 * nothing. Null where the phrase and the text together would be too long for an Answer.
 */
export function recommendedReply(dock: AskingDock, text: string) {
  const round = { attempt_id: dock.attemptId, choice: 'recommended' as const }
  const trimmed = text.trim()
  if (!trimmed) return round
  if (RECOMMENDED_PREFIX.length + trimmed.length > ANSWER_MAX_LENGTH) return null
  return { ...round, text: trimmed }
}

/** Why **Go with recommended** is disabled, in words, or null where it is not. */
export function recommendedBlocked(dock: AskingDock, text: string): string | null {
  if (recommendedReply(dock, text)) return null
  const room = (ANSWER_MAX_LENGTH - RECOMMENDED_PREFIX.length).toLocaleString('en-US')
  return `To go with recommended, your text can be at most ${room} characters, as the phrase counts too.`
}

/**
 * What to show of a reply that was refused, whatever the Run, read afresh, now asks. `drafts` is
 * the text typed for each round, by the Attempt that asked: `kept` is that of the refused round
 * where its box is gone from the screen, and null where it is still there or nothing was typed.
 * Null where no reply was refused.
 */
export function refusedReply(
  dock: AskingDock | null,
  reply: { error: { message: string } | null; variables?: { attempt_id: number } },
  drafts: Record<number, string>,
): { message: string; kept: string | null } | null {
  if (!reply.error || !reply.variables) return null
  const round = reply.variables.attempt_id
  const kept = dock?.attemptId === round ? null : drafts[round]
  return { message: reply.error.message, kept: kept?.trim() ? kept : null }
}

/** What **Carry on without answering** sends: the round it leaves unanswered. */
export function carryOnReply(dock: AskingDock) {
  return { attempt_id: dock.attemptId, choice: 'carry_on' as const }
}

/**
 * What the page says at **Carry on without answering** where it fails the Step, or null where the
 * Step succeeds, as an Agent step does.
 */
export function carryOnWarning(dock: AskingDock): string | null {
  if (!dock.carryOnFails) return null
  return 'Carrying on without answering fails this step, as the Conflict stays unresolved. The branch goes back to where it was before the step, unless you have changed it since.'
}
