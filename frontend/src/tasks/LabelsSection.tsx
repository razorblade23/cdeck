import { useState } from 'react'
import { hasLabel, labelOriginShort, labelOriginText } from './labels'
import { openRun } from '../navigation'
import { useTaskLabels, type Task } from './api'

/** A Card's own Labels, as small chips under it. Its Issue's labels are shown apart. */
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
  const error = add.error ?? remove.error

  const submit = (event: React.FormEvent) => {
    event.preventDefault()
    const trimmed = name.trim()
    if (!trimmed) return
    if (hasLabel(task.labels, trimmed)) return setName('')
    add.mutate(trimmed, { onSuccess: () => setName('') })
  }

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
          {task.labels.map((label) => (
            <li key={label.name} className="label-row">
              <span className="issue-label">{label.name}</span>
              <small className="label-origin muted" title={labelOriginText(label)}>
                {labelOriginShort(label)}
              </small>
              {label.run_id != null && (
                <button type="button" onClick={() => openRun(label.run_id!)}>
                  Run {label.run_id}
                </button>
              )}
              <button
                type="button"
                aria-label={`Remove label ${label.name}`}
                disabled={remove.isPending}
                onClick={() => remove.mutate(label.name)}
              >
                Remove
              </button>
            </li>
          ))}
        </ul>
      )}
      <form onSubmit={submit} style={{ display: 'flex', gap: '0.3rem' }}>
        <input
          aria-label="New label"
          placeholder="Add a label"
          value={name}
          onChange={(event) => setName(event.target.value)}
          style={{ flex: 1 }}
        />
        <button type="submit" disabled={add.isPending || !name.trim()}>
          Add
        </button>
      </form>
      {error && <small role="alert">{error.message}</small>}
    </section>
  )
}
