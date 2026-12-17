import { useState, type FormEvent } from 'react'
import { Icon, type IconName } from '../icons'
import { Markdown } from '../markdown/Markdown'
import {
  useAddNote,
  useComments,
  useDeleteNote,
  useEditNote,
  useNotes,
  type Note,
} from './api'
import { openRun } from '../navigation'
import { mergeTimeline, noteAuthor } from './timeline'
import { useReportUnsaved, type UnsavedText } from './unsavedText'

/**
 * A Task's timeline, oldest first: its Notes, which are only in cdeck and marked so, and, for a
 * Linked Task, its Issue's Comments, merged by time, all rendered as markdown. Notes can be
 * written, edited and deleted here. The Comments are read when this appears, so render it only
 * where they are to be seen; if they can't be read, that is said here, and the Notes still show.
 */
export function Timeline({
  taskId,
  issueNumber,
  issueUrl,
  repo,
  headingIcon,
  reportUnsaved,
}: {
  taskId: number
  /** None for a Local Task, which has no Comments. */
  issueNumber: number | null
  /** The Issue's GitHub URL: relative links in the Comments resolve against it. */
  issueUrl: string | null
  /** The Project's GitHub repo, which `#123` in the Comments refers to. */
  repo?: string
  /** Leads the heading, as those of the Task panel are. */
  headingIcon?: IconName
  /** Told while a new or edited Note has text that is not saved. */
  reportUnsaved?: UnsavedText['report']
}) {
  const notes = useNotes(taskId)
  const comments = useComments(taskId, issueNumber)
  const linked = issueNumber !== null
  const hidden = comments.data?.hidden_count ?? 0
  const entries = mergeTimeline(
    notes.data ?? [],
    comments.data?.comments ?? [],
  )

  return (
    <section aria-label="Timeline" style={{ display: 'grid', gap: '0.5rem' }}>
      <div
        className="timeline-head"
        style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}
      >
        <h3 className="panel-heading">
          {headingIcon && <Icon name={headingIcon} />}
          {linked ? 'Notes and Comments' : 'Notes'}
        </h3>
        {linked && (
          <button
            type="button"
            onClick={() => void comments.refetch()}
            disabled={comments.isFetching}
          >
            Refresh Comments
          </button>
        )}
      </div>
      {linked && comments.isFetching && (
        <p role="status" style={{ margin: 0 }}>
          Loading Comments…
        </p>
      )}
      {linked && comments.error && !comments.isFetching && (
        <p role="alert" style={{ margin: 0, overflowWrap: 'anywhere' }}>
          Could not read the Comments: {comments.error.message}
        </p>
      )}
      {notes.error && (
        <p role="alert" style={{ margin: 0, overflowWrap: 'anywhere' }}>
          Could not read the Notes: {notes.error.message}
        </p>
      )}
      {entries.length === 0 &&
        notes.data &&
        hidden === 0 &&
        !comments.error && (
          <p style={{ margin: 0 }}>
            <em>
              {linked
                ? 'There are no Notes or Comments yet.'
                : 'There are no Notes yet.'}
            </em>
          </p>
        )}
      {entries.length > 0 && (
        <ol
          style={{
            display: 'grid',
            gap: '0.75rem',
            listStyle: 'none',
            margin: 0,
            padding: 0,
          }}
        >
          {entries.map((entry) =>
            entry.kind === 'note' ? (
              <NoteItem
                key={`note-${entry.note.id}`}
                note={entry.note}
                repo={repo}
                reportUnsaved={reportUnsaved}
              />
            ) : (
              // The Comments are only ever replaced as a whole, and their items hold no state.
              <li
                key={`comment-${entry.comment.created_at}-${entry.comment.author}-${entry.comment.text.length}`}
                className="comment"
                style={{ paddingLeft: '0.5rem' }}
              >
                <small
                  className="muted"
                  style={{ display: 'block', overflowWrap: 'anywhere' }}
                >
                  <strong>{entry.comment.author ?? 'Deleted account'}</strong> ·
                  GitHub ·{' '}
                  <time dateTime={entry.comment.created_at}>
                    {new Date(entry.comment.created_at).toLocaleString()}
                  </time>
                </small>
                <Markdown
                  text={entry.comment.text}
                  baseUrl={issueUrl ?? undefined}
                  repo={repo}
                />
              </li>
            ),
          )}
        </ol>
      )}
      {hidden > 0 && (
        <p className="muted" style={{ margin: 0, fontSize: '0.85rem' }}>
          {hidden} hidden {hidden === 1 ? 'Comment' : 'Comments'} on GitHub
        </p>
      )}
      <NoteForm taskId={taskId} reportUnsaved={reportUnsaved} />
    </section>
  )
}

/** One Note: who wrote it and when, marked as only in cdeck, with Edit and Delete. */
function NoteItem({
  note,
  repo,
  reportUnsaved,
}: {
  note: Note
  repo?: string
  reportUnsaved?: UnsavedText['report']
}) {
  const [editing, setEditing] = useState(false)
  const edit = useEditNote()
  const remove = useDeleteNote()

  function submit(text: string) {
    edit.mutate({ id: note.id, text }, { onSuccess: () => setEditing(false) })
  }

  function confirmDelete() {
    if (window.confirm('Delete this Note?')) remove.mutate(note.id)
  }

  return (
    <li className="comment note" style={{ paddingLeft: '0.5rem' }}>
      <small
        className="muted"
        style={{ display: 'block', overflowWrap: 'anywhere' }}
      >
        <strong>{noteAuthor(note)}</strong> ·{' '}
        {note.run_id != null && (
          <>
            <button type="button" onClick={() => openRun(note.run_id!)}>
              Run {note.run_id}
            </button>{' '}
            ·{' '}
          </>
        )}
        <span title="A Note stays in cdeck and is never sent to GitHub">
          Note, only in cdeck
        </span>{' '}
        ·{' '}
        <time dateTime={note.created_at}>
          {new Date(note.created_at).toLocaleString()}
        </time>
        {note.edited_at && (
          <>
            {' '}
            · <em title={new Date(note.edited_at).toLocaleString()}>edited</em>
          </>
        )}
      </small>
      {editing ? (
        <NoteEditor
          initial={note.text}
          label="Edit Note"
          submitLabel="Save Note"
          pending={edit.isPending}
          error={edit.error?.message}
          reportUnsaved={reportUnsaved}
          onSubmit={submit}
          onCancel={() => {
            edit.reset()
            setEditing(false)
          }}
        />
      ) : (
        <>
          <Markdown text={note.text} repo={repo} />
          <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
            <button type="button" onClick={() => setEditing(true)}>
              Edit
            </button>
            <button
              type="button"
              onClick={confirmDelete}
              disabled={remove.isPending}
            >
              Delete
            </button>
          </div>
          {remove.error && (
            <p role="alert" style={{ margin: 0 }}>
              Could not delete the Note: {remove.error.message}
            </p>
          )}
        </>
      )}
    </li>
  )
}

/** Writing a new Note, which stays in cdeck. */
function NoteForm({
  taskId,
  reportUnsaved,
}: {
  taskId: number
  reportUnsaved?: UnsavedText['report']
}) {
  const add = useAddNote(taskId)
  const [open, setOpen] = useState(false)

  if (!open) {
    return (
      <div>
        <button type="button" onClick={() => setOpen(true)}>
          Add a Note
        </button>
      </div>
    )
  }
  return (
    <NoteEditor
      initial=""
      label="New Note"
      submitLabel="Add Note"
      pending={add.isPending}
      error={add.error?.message}
      reportUnsaved={reportUnsaved}
      onSubmit={(text) => add.mutate(text, { onSuccess: () => setOpen(false) })}
      onCancel={() => {
        add.reset()
        setOpen(false)
      }}
    />
  )
}

function NoteEditor({
  initial,
  label,
  submitLabel,
  pending,
  error,
  reportUnsaved,
  onSubmit,
  onCancel,
}: {
  initial: string
  label: string
  submitLabel: string
  pending: boolean
  error?: string
  reportUnsaved?: UnsavedText['report']
  onSubmit: (text: string) => void
  onCancel: () => void
}) {
  const [text, setText] = useState(initial)
  useReportUnsaved(text.trim() !== initial.trim(), reportUnsaved)

  function submit(event: FormEvent) {
    event.preventDefault()
    if (text.trim()) onSubmit(text)
  }

  return (
    <form onSubmit={submit} style={{ display: 'grid', gap: '0.5rem' }}>
      <textarea
        aria-label={label}
        placeholder="Markdown works. A Note stays in cdeck and never goes to GitHub."
        value={text}
        onChange={(e) => setText(e.target.value)}
        rows={4}
        autoFocus
      />
      <div style={{ display: 'flex', gap: '0.5rem' }}>
        <button
          type="submit"
          data-variant="primary"
          disabled={pending || !text.trim()}
        >
          {submitLabel}
        </button>
        <button type="button" onClick={onCancel}>
          Cancel
        </button>
      </div>
      {error && (
        <p role="alert" style={{ margin: 0 }}>
          Could not save the Note: {error}
        </p>
      )}
    </form>
  )
}
