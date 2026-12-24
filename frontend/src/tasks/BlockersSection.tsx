import { useState } from 'react'
import { useBlockerChoices, useTaskBlockers, type Task } from './api'
import { FoldRow } from './Fold'
import { blockersSummary } from './panelParts'
import { placeName } from './parentCard'
import { askingAboutRuns, queuedRunsRefusal } from './queuedRuns'
import { useRunsConfirmation } from './useRunsConfirmation'
import { taskNumber } from './taskNumber'

/**
 * The Task panel's blockers: what blocks the Task and what it blocks, each opening in the panel
 * (the state markers above it say that the Task is Blocked),
 * with a choice to add a blocker and a button to remove one. A row that folds, open at first only
 * while the Task is Blocked. The same in the phone layout.
 */
export function BlockersSection({ task, onOpen }: { task: Task; onOpen: (taskId: number) => void }) {
  const { add, remove } = useTaskBlockers(task.id)
  const [chosen, setChosen] = useState('')
  const choices = useBlockerChoices(task.id).data ?? []
  // A Task chosen here may stop being offered, as when it moves to Done: then nothing is chosen.
  const choice = choices.some((c) => String(c.id) === chosen) ? chosen : ''
  const runs = useRunsConfirmation()
  // A refusal for Queued Runs is asked in the dialog, not shown as an error.
  const error = add.error ?? (queuedRunsRefusal(remove.error) ? null : remove.error)

  /** Removes a blocker, first asking about the Queued Runs that frees, if any. */
  const removeBlocker = (blockerId: number) =>
    void askingAboutRuns(
      (runsAnswered) => remove.mutateAsync({ blockerId, runsAnswered }),
      runs.ask('Remove'),
    ).catch(() => {}) // a refusal shows as `remove.error`

  const open = ({ id, number, title }: { id: number; number: number; title: string }) => (
    <button
      type="button"
      className="task-number"
      aria-label={`Open ${taskNumber(number)} ${title}`}
      onClick={() => onOpen(id)}
    >
      {taskNumber(number)}
    </button>
  )

  return (
    <FoldRow
      label="Blockers"
      icon="lock"
      name="Blocked by"
      summary={blockersSummary(task)}
      openAtFirst={task.blocked}
      always={
        <>
          {error && <small role="alert">{error.message}</small>}
          {runs.dialog}
        </>
      }
    >
      {task.blocked_by.length > 0 && (
        <ul className="related-rows">
          {task.blocked_by.map((b) => (
            <li key={b.id}>
              {open(b)}
              <span className="related-title">{b.title}</span>
              <small>
                {placeName(b)}
                {b.column === 'done' && b.wontfix && ' · wontfix'}
              </small>
              <button
                type="button"
                aria-label={`Remove blocker ${taskNumber(b.number)}`}
                disabled={remove.isPending}
                onClick={() => removeBlocker(b.id)}
              >
                Remove
              </button>
            </li>
          ))}
        </ul>
      )}
      <form
        onSubmit={(event) => {
          event.preventDefault()
          if (choice === '') return
          add.mutate(Number(choice), { onSuccess: () => setChosen('') })
        }}
        className="add-row"
      >
        <select
          aria-label="New blocker"
          value={choice}
          onChange={(event) => setChosen(event.target.value)}
        >
          <option value="">Add a blocker</option>
          {choices.map((c) => (
            <option key={c.id} value={c.id}>
              {taskNumber(c.number)} {c.title}
            </option>
          ))}
        </select>
        <button type="submit" disabled={add.isPending || choice === ''}>
          Add
        </button>
      </form>
      {task.blocks.length > 0 && (
        <>
          <h4 className="panel-heading">Blocks</h4>
          <ul className="related-rows">
            {task.blocks.map((b) => (
              <li key={b.id}>
                {open(b)}
                <span className="related-title">{b.title}</span>
                <small>{placeName(b)}</small>
              </li>
            ))}
          </ul>
        </>
      )}
    </FoldRow>
  )
}
