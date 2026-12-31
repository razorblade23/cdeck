import { useState, type FormEvent } from 'react'
import { ApiError } from '../api/client'
import { useDialogProps } from '../dialogProps'
import { useBackToClose } from '../navigation'
import type { Project } from '../projects/api'
import { COLUMNS, type BoardColumnName } from '../tasks/api'
import { usePromoteIdea, type Idea } from './api'

type Props = { idea: Idea; projects: Project[]; onClose: () => void }

type Row = { title: string; body: string; column: BoardColumnName }

/** Promote an Idea into one or more Tasks. The first row is filled in from the Idea. */
export function PromoteDialog({ idea, projects, onClose }: Props) {
  const promote = usePromoteIdea(idea.id)
  const dialogProps = useDialogProps('10%')
  useBackToClose(onClose)
  const [projectId, setProjectId] = useState<number | null>(
    idea.project_archived ? null : idea.project_id,
  )
  const [rows, setRows] = useState<Row[]>([
    { title: idea.text.split('\n')[0].slice(0, 200), body: idea.text, column: 'later' },
  ])

  function setRow(index: number, patch: Partial<Row>) {
    setRows((current) => current.map((row, i) => (i === index ? { ...row, ...patch } : row)))
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    if (projectId === null) return
    promote.mutate(
      {
        project_id: projectId,
        tasks: rows.map((row) => ({
          title: row.title,
          body: row.body === '' ? null : row.body,
          column: row.column,
        })),
      },
      { onSuccess: onClose },
    )
  }

  const error = promote.error
  const message =
    error instanceof ApiError && error.reason === 'wip_limit_reached'
      ? 'Now is full. Nothing was promoted; pick another Column for some Tasks.'
      : error?.message

  return (
    <dialog
      open
      aria-label="Promote Idea"
      className={dialogProps.className}
      style={{ ...dialogProps.style, maxWidth: '40rem' }}
    >
      <form onSubmit={submit} style={{ display: 'grid', gap: 8 }}>
        <h2 style={{ margin: 0, fontSize: '1.1rem' }}>Promote Idea into Tasks</h2>
        <label>
          Project{' '}
          <select
            required
            value={projectId ?? ''}
            onChange={(e) => setProjectId(e.target.value === '' ? null : Number(e.target.value))}
          >
            <option value="" disabled>
              Pick a Project…
            </option>
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </label>
        {idea.project_archived && (
          <small>This Idea's Project ({idea.project_name}) is archived. Pick another.</small>
        )}
        {rows.map((row, index) => (
          <fieldset key={index} style={{ display: 'grid', gap: 6 }}>
            <legend>Task {index + 1}</legend>
            <input
              aria-label={`Title ${index + 1}`}
              value={row.title}
              onChange={(e) => setRow(index, { title: e.target.value })}
              required
            />
            <textarea
              aria-label={`Body ${index + 1}`}
              value={row.body}
              onChange={(e) => setRow(index, { body: e.target.value })}
              rows={3}
            />
            <label>
              Column{' '}
              <select
                value={row.column}
                onChange={(e) => setRow(index, { column: e.target.value as BoardColumnName })}
              >
                {COLUMNS.map((c) => (
                  <option key={c.name} value={c.name}>
                    {c.label}
                  </option>
                ))}
              </select>
            </label>
            {rows.length > 1 && (
              <button type="button" onClick={() => setRows(rows.filter((_, i) => i !== index))}>
                Remove
              </button>
            )}
          </fieldset>
        ))}
        <button
          type="button"
          onClick={() => setRows([...rows, { title: '', body: '', column: 'later' }])}
        >
          Add another Task
        </button>
        {message && (
          <p role="alert" style={{ margin: 0 }}>
            {message}
          </p>
        )}
        <div style={{ display: 'flex', gap: 6 }}>
          <button
            type="submit"
            data-variant="primary"
            disabled={promote.isPending || projectId === null}
          >
            Promote
          </button>
          <button type="button" onClick={onClose}>
            Cancel
          </button>
        </div>
      </form>
    </dialog>
  )
}
