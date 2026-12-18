import { useCallback, useState, type ReactNode } from 'react'
import type { QueuedRun } from './queuedRuns'
import { RunsDialog } from './RunsDialog'

/**
 * The Runs dialog for a part of the page: `ask(act)` gives what `askingAboutRuns` calls to ask
 * you, and `dialog` is to be rendered, the dialog while it asks. `question`, if given, makes the
 * heading from the Runs, in place of what happens to them.
 */
export function useRunsConfirmation(): {
  ask: (act: string, question?: (runs: QueuedRun[]) => string) => (runs: QueuedRun[]) => Promise<boolean>
  dialog: ReactNode
} {
  const [asking, setAsking] = useState<{
    runs: QueuedRun[]
    act: string
    question?: string
    answer: (yes: boolean) => void
  } | null>(null)
  const ask = useCallback(
    (act: string, question?: (runs: QueuedRun[]) => string) => (runs: QueuedRun[]) =>
      new Promise<boolean>((resolve) =>
        setAsking({
          runs,
          act,
          question: question?.(runs),
          answer: (yes) => {
            setAsking(null)
            resolve(yes)
          },
        }),
      ),
    [],
  )
  const dialog = asking && (
    <RunsDialog
      // A new list is a new question: its focus starts afresh.
      key={asking.runs.map((r) => r.id).join(',')}
      runs={asking.runs}
      act={asking.act}
      question={asking.question}
      onConfirm={() => asking.answer(true)}
      onKeep={() => asking.answer(false)}
    />
  )
  return { ask, dialog }
}
