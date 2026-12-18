import { useState } from 'react'
import { beginsWorkflow, canMakeYours, hasLabel, labelOriginShort, labelOriginText } from './labels'
import { openRun } from '../navigation'
import { useLabelTriggers, useTaskLabels, type Task } from './api'
import { FoldRow } from './Fold'
import { countSummary } from './panelParts'
import { askingAboutRuns, queuedRunsRefusal } from './queuedRuns'
import { useRunsConfirmation } from './useRunsConfirmation'

/** A Card's own Labels, as small chips under it. */
export function CardLabels({ task }: { task: Task }) {
  if (task.labels.length === 0) return null
  return (
    <div className="card-part card-issue">
      {task.labels.map((label) => (
        <span key={label.name} className="issue-label" title={labelOriginText(label)}>
          {label.name}
        </span>
      ))}
    </div>
  )
}

/**
 * The Task panel's Labels, as a row that folds: each with who set it, a button to remove it, and a
 * field to add one.
 */
export function LabelsSection({ task }: { task: Task }) {
  const { add, remove } = useTaskLabels(task.id)
  const [name, setName] = useState('')
  const triggers = useLabelTriggers(task.id).data ?? []
  const runs = useRunsConfirmation()
  // A refusal for Queued Runs is asked in the dialog, not shown as an error.
  const error = (queuedRunsRefusal(add.error) ? null : add.error) ?? remove.error
  const typedBegins = beginsWorkflow(triggers, name)

  /**
   * Adds a Label. `wontfix` on a Task in Done first asks about the Queued Runs waiting for it as a
   * blocker, which it Cancels, if any. `onAdded` runs once it is added.
   */
  const addLabel = (label: string, onAdded?: () => void) =>
    void askingAboutRuns(
      (runsAnswered) => add.mutateAsync({ name: label, runsAnswered }),
      runs.ask('Finish as wontfix'),
    )
      .then((result) => result.done && onAdded?.())
      .catch(() => {}) // a refusal shows as `add.error`

  const submit = (event: React.FormEvent) => {
    event.preventDefault()
    const trimmed = name.trim()
    if (!trimmed) return
    if (hasLabel(task.labels, trimmed) && !makesItYours(trimmed)) return setName('')
    addLabel(trimmed, () => setName(''))
  }

  /** Adding a Label that an Agent, cdeck or the copy set makes it yours, and fires its Trigger. */
  const makesItYours = (typed: string) =>
    task.labels.some(
      (label) => label.name.toLowerCase() === typed.toLowerCase() && canMakeYours(label),
    )

  return (
    <FoldRow
      label="Labels"
      icon="label"
      name="Labels"
      summary={countSummary(task.labels.length)}
      always={
        <>
          {error && <small role="alert">{error.message}</small>}
          {runs.dialog}
        </>
      }
    >
      {task.labels.length > 0 && (
        <ul className="related-rows">
          {task.labels.map((label) => {
            const begins = beginsWorkflow(triggers, label.name)
            return (
              <li key={label.name} className="label-row">
                <span className="issue-label">{label.name}</span>
                <small className="label-origin muted" title={labelOriginText(label)}>
                  {labelOriginShort(label)}
                </small>
                <span className="label-buttons">
                  {label.run_id != null && (
                    <button type="button" onClick={() => openRun(label.run_id!)}>
                      Run {label.run_id}
                    </button>
                  )}
                  {begins && canMakeYours(label) && (
                    <button
                      type="button"
                      aria-label={`Make Label ${label.name} yours: begins ${begins}`}
                      title={`Makes it yours, and begins the Workflow ${begins}`}
                      disabled={add.isPending}
                      onClick={() => addLabel(label.name)}
                    >
                      Make it yours (begins {begins})
                    </button>
                  )}
                  <button
                    type="button"
                    aria-label={`Remove Label ${label.name}`}
                    disabled={remove.isPending}
                    onClick={() => remove.mutate(label.name)}
                  >
                    Remove
                  </button>
                </span>
              </li>
            )
          })}
        </ul>
      )}
      <form onSubmit={submit} className="add-row">
        <input
          aria-label="New Label"
          placeholder="Add a Label"
          list={`label-triggers-${task.id}`}
          value={name}
          onChange={(event) => setName(event.target.value)}
        />
        <datalist id={`label-triggers-${task.id}`}>
          {triggers.map((trigger) => (
            <option key={trigger.label} value={trigger.label}>
              Begins {trigger.workflow_name}
            </option>
          ))}
        </datalist>
        <button type="submit" disabled={add.isPending || !name.trim()}>
          Add
        </button>
      </form>
      {typedBegins && (
        <small role="note">Adding this Label begins the Workflow {typedBegins}.</small>
      )}
    </FoldRow>
  )
}
