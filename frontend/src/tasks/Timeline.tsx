import { useId, useRef, useState, type FormEvent } from 'react'
import { flushSync } from 'react-dom'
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
import { mergeTimeline, noteAuthor, visibleTimeline } from './timeline'
import { ClampedBody } from './ClampedBody'
import { TIMELINE_LINES } from './panelParts'
import { useReportUnsaved, type UnsavedText } from './unsavedText'

/**
 * A Task's timeline, oldest first: its Notes, which are only in cdeck and marked so, and, for a
 * Linked Task, its Issue's Comments, merged by time, all rendered as markdown. A long one shows
 * its first lines, and of 3 or more Comments only the newest until the earlier are asked for;
 * both stay as they are while this is shown, and not after. Notes can be
 * written, edited and deleted here. The Comments are read when this appears, so render it only
 * where they are to be seen; if they can't be read, that is said here, and the Notes still show.
 */
export function Timeline({
  taskId,
  projectId,
  issueNumber,
  issueUrl,
  repo,
  headingIcon,
  reportUnsaved,
}: {
  taskId: number
  /** The Task's Project, where a `T-42` in the Notes and Comments is looked up. */
  projectId: number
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
  const [showEarlier, setShowEarlier] = useState(false)
  const { entries, earlier } = visibleTimeline(
    mergeTimeline(notes.data ?? [], comments.data?.comments ?? []),
    showEarlier,
  )
  const listId = useId()
  const earlierToggle = useRef<HTMLButtonElement>(null)

  function toggleEarlier() {
    if (!showEarlier) return setShowEarlier(true)
    // As with Show less: the list shrinks below the button, which is kept in view.
    flushSync(() => setShowEarlier(false))
    earlierToggle.current?.scrollIntoView({ block: 'nearest' })
  }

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
      {earlier > 0 && (
        <button
          ref={earlierToggle}
          type="button"
          className="quiet-button earlier-comments"
          aria-expanded={showEarlier}
          aria-controls={listId}
          onClick={toggleEarlier}
        >
          <Icon name="chevronDown" className="fold-chevron" />
          {showEarlier
            ? 'Hide earlier Comments'
            : `Show ${earlier} earlier ${earlier === 1 ? 'Comment' : 'Comments'}`}
        </button>
      )}
      {entries.length > 0 && (
        <ol
          id={listId}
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
                projectId={projectId}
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
                <ClampedBody lines={TIMELINE_LINES}>
                  <Markdown
                    projectId={projectId}
                    text={entry.comment.text}
                    baseUrl={issueUrl ?? undefined}
                    repo={repo}
                  />
                </ClampedBody>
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
  projectId,
  repo,
  reportUnsaved,
}: {
  note: Note
  projectId: number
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
          <ClampedBody lines={TIMELINE_LINES}>
            <Markdown text={note.text} projectId={projectId} repo={repo} />
          </ClampedBody>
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
