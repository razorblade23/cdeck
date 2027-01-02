/**
 * What the pages say of a suggestion of Triage's (ADR-0089): at its Gate, and on a Task that
 * accepting it closed. The question the Card and the Desk show comes from the server, which sends
 * the same words in the Notification.
 */
// The `.ts` extension lets node's test runner load this file.
import type { components } from '../api/schema'
import type { Answer } from '../tasks/refusals.ts'
import { placeName } from '../tasks/parentCard.ts'
import { taskNumber } from '../tasks/taskNumber.ts'
import { assessmentText } from '../tasks/track.ts'

export type Suggestion = components['schemas']['SuggestionRead']

/** The key of the Gate cdeck adds for a suggestion. */
export const SUGGESTION_GATE_KEY = 'cdeck:suggestion'

export type SuggestionView = {
  question: string
  /** Text from an Agent, shown as it is. */
  reason: string
  related: { taskId: number; name: string; title: string; column: string }[]
  /** What Triage gave, saved only by the Answer that doesn't close the Task. */
  assessment: string
  /** The Track the Task would have. */
  track: string
  /** The words of the Gate's two buttons, by the Answer each sends. */
  labels: Record<string, string>
}

export function suggestionView(suggestion: Suggestion): SuggestionView {
  return {
    question: suggestion.question,
    reason: suggestion.reason,
    related: suggestion.related.map((task) => ({
      taskId: task.task_id,
      name: taskNumber(task.number),
      title: task.title,
      column: placeName(task),
    })),
    assessment: assessmentText(suggestion.assessment) ?? '',
    track: suggestion.track,
    labels:
      suggestion.value === 'blocked'
        ? { accept: 'Add blocker', refuse: 'Go on without it' }
        : { accept: 'Close as wontfix', refuse: 'Keep it' },
  }
}

/** Why a Task was closed, in parts, so that the Task it names can be a link. */
export type ClosedBy = {
  text: string
  before: string
  task: { taskId: number; name: string } | null
  after: string
}

/**
 * Why accepting a Close suggestion closed the Task; null for any other. The server gives an
 * accepted suggestion with a Task only while that is what put it in Done.
 */
export function closedBy(suggestion: Suggestion | null | undefined): ClosedBy | null {
  if (suggestion?.answer !== 'accept' || suggestion.value === 'blocked') return null
  const [first, ...rest] = suggestion.related
  const task =
    suggestion.value === 'duplicate' && first
      ? { taskId: first.task_id, name: taskNumber(first.number) }
      : null
  const before =
    suggestion.value === 'duplicate'
      ? `Closed as a duplicate${task ? ' of ' : ''}`
      : suggestion.value === 'already_done'
        ? 'Closed as already done'
        : 'Closed as not worth doing'
  const after = task && rest.length > 0 ? ` and ${rest.length} more` : ''
  return { text: `${before}${task?.name ?? ''}${after}`, before, task, after }
}

/** The Answer as it is sent again, once you answered a question of the finish it makes. */
export function withAnswer(
  sent: components['schemas']['RunAnswer'],
  more: Answer,
): components['schemas']['RunAnswer'] {
  if ('finish_children' in more) return { ...sent, children: more.finish_children }
  if ('runs_answered' in more) return { ...sent, runs_answered: more.runs_answered }
  // A full Now is asked about only as a Session opens.
  return sent
}
