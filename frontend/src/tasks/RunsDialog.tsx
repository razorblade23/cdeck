import { useDialogProps } from '../dialogProps'
import { useBackToClose } from '../navigation'
import { actWithRuns, runsQuestion, type QueuedRun } from './queuedRuns'
import { taskNumber } from './taskNumber'

type Props = {
  runs: QueuedRun[]
  /** The act asked about, as its button begins: "Remove", "Finish as wontfix". */
  act: string
  /** The heading, if not what happens to the Runs: `Delete "…"? It would start Run 114 on T-690`. */
  question?: string
  onConfirm: () => void
  /** Do nothing. */
  onKeep: () => void
}

/**
 * An act would start or Cancel Queued Runs: each named, on its blocked Task's Card, and two
 * answers, the act with what it does to them, or **Keep the blocker**, which does nothing. The
 * same for every act that asks it, in the phone layout too.
 */
export function RunsDialog({ runs, act, question, onConfirm, onKeep }: Props) {
  const dialogProps = useDialogProps()
  useBackToClose(onKeep)
  // Cancelling a Run loses its place, so then Enter keeps things as they are.
  const cancels = runs.some((r) => r.effect === 'cancel')

  return (
    <dialog
      open
      aria-label="Queued Runs"
      {...dialogProps}
      className={`${dialogProps.className ?? ''} runs-dialog`.trim()}
    >
      <form
        onSubmit={(e) => {
          e.preventDefault()
          onConfirm()
        }}
      >
        <h2>{question ?? runsQuestion(runs)}</h2>
        <ul className="runs-dialog-list">
          {runs.map((run) => (
            <li key={run.id}>
              <strong>
                Run {run.id} on {taskNumber(run.task_number)}
              </strong>
              <div className="runs-dialog-card">
                <span className="muted">{taskNumber(run.task_number)}</span> {run.task_title}
              </div>
              <small className="muted">
                Queued, waiting for its blockers.{' '}
                {run.effect === 'start'
                  ? 'It then takes its turn in the Queue.'
                  : 'It is then Cancelled.'}
              </small>
            </li>
          ))}
        </ul>
        <div className="runs-dialog-buttons">
          <button type="submit" data-variant={cancels ? 'danger' : 'primary'} autoFocus={!cancels}>
            {actWithRuns(act, runs)}
          </button>
          <button type="button" onClick={onKeep} autoFocus={cancels}>
            Keep the blocker
          </button>
        </div>
      </form>
    </dialog>
  )
}
