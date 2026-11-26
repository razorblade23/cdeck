import { useState, type FormEvent } from 'react'
import { useProjects } from '../projects/api'
import { useDeleteTask, useLinkTask, useUpdateTask, type Task } from './api'
import { HandoffNoteSection } from './HandoffNote'
import type { NoteDrafts } from './noteDrafts'
import { SessionControls, type Opening } from './SessionControls'

type Props = {
  task: Task
  onClose: () => void
  opening: Opening
  noteDrafts: NoteDrafts
}

/**
 * Detail panel: edit a Local Task's title and body, or delete a Task after confirming. A Linked
 * Task's title and body come from its Issue, so they are read-only. It also shows the Task's
 * Session, or offers Start or Resume, and its Handoff note, which can be edited.
 */
export function TaskPanel({ task, onClose, opening, noteDrafts }: Props) {
  const update = useUpdateTask(task.id)
  const remove = useDeleteTask(task.id)
  const [title, setTitle] = useState(task.title)
  const [body, setBody] = useState(task.body ?? '')
  const linked = task.issue_number !== null
  const project = useProjects().data?.find((p) => p.id === task.project_id)
  const canLink = !linked && Boolean(project?.github_repo)

  function save(event: FormEvent) {
    event.preventDefault()
    if (linked) return
    update.mutate({ title, body: body.trim() === '' ? null : body })
  }

  function confirmDelete() {
    const dismissal = linked
      ? ` Issue #${task.issue_number} will be dismissed: Sync will not bring it back.`
      : ''
    const running = task.has_session === true
    const stopping = running ? ' Its Session will be stopped, which ends Claude Code.' : ''
    const question = `Delete "${task.title}"?${stopping}${dismissal} This cannot be undone.`
    if (window.confirm(question)) {
      // Confirmed only if warned: a Session not known of here makes the delete be refused.
      remove.mutate(running, { onSuccess: onClose })
    }
  }

  const error = update.error?.message ?? remove.error?.message ?? null

  return (
    <aside
      aria-label="Task details"
      style={{ width: '22rem', flexShrink: 0, borderLeft: '1px solid #8884', paddingLeft: '1rem' }}
    >
      <div style={{ display: 'grid', marginBottom: '0.75rem' }}>
        <SessionControls task={task} opening={opening} />
      </div>
      <div style={{ marginBottom: '0.75rem' }}>
        <HandoffNoteSection task={task} drafts={noteDrafts} />
      </div>
      <form onSubmit={save} style={{ display: 'grid', gap: '0.75rem' }}>
        {linked && (
          <p style={{ margin: 0, fontSize: '0.85rem' }}>
            Title and body come from{' '}
            <a href={task.issue_url ?? undefined} target="_blank" rel="noreferrer">
              issue #{task.issue_number}
            </a>
            . Edit them on GitHub.
          </p>
        )}
        {/* A Linked Task shows the Task itself, so a Sync's changes appear while it is open. */}
        <label>
          Title
          <input
            value={linked ? task.title : title}
            onChange={(e) => setTitle(e.target.value)}
            readOnly={linked}
            required
          />
        </label>
        <label>
          Body (markdown)
          <textarea
            value={linked ? (task.body ?? '') : body}
            onChange={(e) => setBody(e.target.value)}
            readOnly={linked}
            rows={10}
          />
        </label>
        {error && (
          <p role="alert" style={{ color: 'crimson', margin: 0 }}>
            {error}
          </p>
        )}
        <div style={{ display: 'flex', gap: '0.5rem' }}>
          {!linked && (
            <button type="submit" disabled={update.isPending}>
              Save
            </button>
          )}
          <button type="button" onClick={onClose}>
            Close
          </button>
          <button type="button" onClick={confirmDelete} disabled={remove.isPending}>
            Delete
          </button>
        </div>
      </form>
      {canLink && <LinkToIssue taskId={task.id} />}
    </aside>
  )
}

/** Ties a Local Task to an open Issue by its number. */
function LinkToIssue({ taskId }: { taskId: number }) {
  const link = useLinkTask(taskId)
  const [number, setNumber] = useState('')

  function submit(event: FormEvent) {
    event.preventDefault()
    link.mutate(Number(number))
  }

  return (
    <form onSubmit={submit} style={{ display: 'grid', gap: '0.5rem', marginTop: '1.5rem' }}>
      <label>
        Issue number
        <input
          type="number"
          min={1}
          step={1}
          value={number}
          onChange={(e) => setNumber(e.target.value)}
          required
        />
      </label>
      <p style={{ margin: 0, fontSize: '0.85rem' }}>
        The Issue's title and body will replace this Task's text.
      </p>
      {link.error && (
        <p role="alert" style={{ color: 'crimson', margin: 0 }}>
          Could not link: {link.error.message}
        </p>
      )}
      <button type="submit" disabled={link.isPending} style={{ justifySelf: 'start' }}>
        {link.isPending ? 'Linking…' : 'Link to issue'}
      </button>
    </form>
  )
}
