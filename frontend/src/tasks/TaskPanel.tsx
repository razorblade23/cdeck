import { useState, type FormEvent } from 'react'
import { useDeleteTask, useUpdateTask, type Task } from './api'

type Props = { projectId: number; task: Task; onClose: () => void }

/** Detail panel: edit a Task's title and body, or delete it after confirming. */
export function TaskPanel({ projectId, task, onClose }: Props) {
  const update = useUpdateTask(projectId, task.id)
  const remove = useDeleteTask(projectId, task.id)
  const [title, setTitle] = useState(task.title)
  const [body, setBody] = useState(task.body ?? '')

  function save(event: FormEvent) {
    event.preventDefault()
    update.mutate({ title, body: body.trim() === '' ? null : body })
  }

  function confirmDelete() {
    if (window.confirm(`Delete "${task.title}"? This cannot be undone.`)) {
      remove.mutate(undefined, { onSuccess: onClose })
    }
  }

  const error = update.error?.message ?? remove.error?.message ?? null

  return (
    <aside
      aria-label="Task details"
      style={{ width: '22rem', flexShrink: 0, borderLeft: '1px solid #8884', paddingLeft: '1rem' }}
    >
      <form onSubmit={save} style={{ display: 'grid', gap: '0.75rem' }}>
        <label>
          Title
          <input value={title} onChange={(e) => setTitle(e.target.value)} required />
        </label>
        <label>
          Body (markdown)
          <textarea value={body} onChange={(e) => setBody(e.target.value)} rows={10} />
        </label>
        {error && (
          <p role="alert" style={{ color: 'crimson', margin: 0 }}>
            {error}
          </p>
        )}
        <div style={{ display: 'flex', gap: '0.5rem' }}>
          <button type="submit" disabled={update.isPending}>
            Save
          </button>
          <button type="button" onClick={onClose}>
            Close
          </button>
          <button type="button" onClick={confirmDelete} disabled={remove.isPending}>
            Delete
          </button>
        </div>
      </form>
    </aside>
  )
}
