import { FinishChildrenDialog } from '../tasks/FinishChildrenDialog'
import { RunsDialog } from '../tasks/RunsDialog'
import type { Question } from '../tasks/refusals'

/**
 * What your own finish of a Task asks before anything changes, asked of an Answer that would
 * finish one: its open Child Tasks, then the Queued Runs it would start or Cancel.
 */
export function FinishQuestions({
  question,
  onCancel,
}: {
  question: Question | null
  /** Nothing is done, and the Gate stays. */
  onCancel: () => void
}) {
  if (question?.kind === 'children') {
    return (
      <FinishChildrenDialog
        refusal={question.refusal}
        onConfirm={question.answer}
        onCancel={onCancel}
      />
    )
  }
  if (question?.kind === 'runs') {
    return (
      <RunsDialog
        // A new list is a new question: its focus starts afresh.
        key={question.runs.map((r) => r.id).join(',')}
        runs={question.runs}
        act={question.act}
        onConfirm={question.answer}
        onKeep={onCancel}
      />
    )
  }
  return null
}
