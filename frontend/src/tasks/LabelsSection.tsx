import { useState } from 'react'
import { beginsWorkflow, canMakeYours, hasLabel, labelOriginShort, labelOriginText } from './labels'
import { openRun } from '../navigation'
import { useLabelTriggers, useTaskLabels, type Task } from './api'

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

/** The Task panel's Labels: each with who set it, a button to remove it, and a field to add one. */
export function LabelsSection({ task }: { task: Task }) {
  const { add, remove } = useTaskLabels(task.id)
  const [name, setName] = useState('')
  const triggers = useLabelTriggers(task.id).data ?? []
  const error = add.error ?? remove.error
  const typedBegins = beginsWorkflow(triggers, name)

  const submit = (event: React.FormEvent) => {
    event.preventDefault()
    const trimmed = name.trim()
    if (!trimmed) return
    if (hasLabel(task.labels, trimmed) && !makesItYours(trimmed)) return setName('')
    add.mutate(trimmed, { onSuccess: () => setName('') })
  }

  /** Adding a Label that an Agent, cdeck or the copy set makes it yours, and fires its Trigger. */
  const makesItYours = (typed: string) =>
    task.labels.some(
      (label) => label.name.toLowerCase() === typed.toLowerCase() && canMakeYours(label),
    )

  return (
    <section aria-label="Labels" style={{ display: 'grid', gap: '0.4rem' }}>
      <h3 className="panel-heading">Labels</h3>
      {task.labels.length > 0 && (
        <ul
          style={{
            listStyle: 'none',
            margin: 0,
            padding: 0,
            display: 'grid',
            gap: '0.25rem',
          }}
        >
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
                      onClick={() => add.mutate(label.name)}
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
      <form onSubmit={submit} style={{ display: 'flex', gap: '0.3rem' }}>
        <input
          aria-label="New Label"
          placeholder="Add a Label"
          list={`label-triggers-${task.id}`}
          value={name}
          onChange={(event) => setName(event.target.value)}
          style={{ flex: 1 }}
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
      {error && <small role="alert">{error.message}</small>}
    </section>
  )
}
