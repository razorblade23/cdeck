import {
  useId,
  useLayoutEffect,
  useReducer,
  useRef,
  useState,
  type FormEvent,
  type Ref,
} from 'react'
import { flushSync } from 'react-dom'
import { Icon, type IconName } from '../icons'
import { Markdown } from '../markdown/Markdown'
import {
  useAddNote,
  useComments,
  useDeleteNote,
  useEditNote,
  useMarkNote,
  useNotes,
  type ColumnName,
  type Note,
} from './api'
import { openRun } from '../navigation'
import { comingBackSentence } from './comingBack'
import { categoryName, type CategoryOrPlain } from './noteCategory'
import { CategoryField, CategoryFilters, SupersededLine, SupersedeForm } from './NoteMarking'
import { categoryFilters, passesFilters } from './noteMarks'
import { mergeTimeline, noteAuthor, noteUnsaved, visibleTimeline } from './timeline'
import { ClampedBody } from './ClampedBody'
import { TIMELINE_LINES } from './panelParts'
import { ChosenFiles, FailedActions, FileButton, UploadOutcome } from './taskFiles'
import { useReportUnsaved, type UnsavedText } from './unsavedText'
import { useTaskFiles } from './useTaskFiles'
import { useLeaveGuard } from '../workflows/useLeaveGuard'

/**
 * A Task's timeline, oldest first: its Notes, which are only in cdeck and marked so, and, for a
 * Linked Task, its Issue's Comments, merged by time, all rendered as markdown. A long one shows
 * its first lines, and of 3 or more Comments only the newest until the earlier are asked for;
 * both stay as they are while this is shown, and not after. A Superseded Note is folded to one line
 * in its place, and with Notes of two or more Categories there are filters above the list. Notes
 * can be written, edited, marked and deleted here, with files attached, except in Done. The Comments are read when this appears, so render it only
 * where they are to be seen; if they can't be read, that is said here, and the Notes still show.
 */
export function Timeline({
  taskId,
  column,
  projectId,
  issueNumber,
  issueUrl,
  repo,
  headingIcon,
  whole = false,
  reportUnsaved,
}: {
  taskId: number
  /** The Task's Column, which says whether files can be attached to its Notes. */
  column: ColumnName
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
  /**
   * Show every entry in full, none shortened, folded or left out: for text you are about to
   * approve.
   */
  whole?: boolean
  /** Told while a new or edited Note has text that is not saved. */
  reportUnsaved?: UnsavedText['report']
}) {
  const notes = useNotes(taskId)
  const comments = useComments(taskId, issueNumber)
  const linked = issueNumber !== null
  const hidden = comments.data?.hidden_count ?? 0
  const [showEarlier, setShowEarlier] = useState(false)
  const filters = whole ? [] : categoryFilters(notes.data ?? [])
  const [pressed, setPressed] = useState<CategoryOrPlain[]>([])
  // A filter that is no longer offered, as when its last Note changed Category, holds nothing back.
  const chosen = pressed.filter((one) => filters.includes(one))
  const filtering = chosen.length > 0
  const merged = visibleTimeline(
    mergeTimeline(notes.data ?? [], comments.data?.comments ?? []),
    showEarlier || whole,
  )
  // Comments have no Category. Notes stay in the list, hidden, so that none loses what is typed.
  const entries = filtering ? merged.entries.filter((e) => e.kind === 'note') : merged.entries
  const earlier = filtering ? 0 : merged.earlier
  const noteElements = useRef(new Map<number, HTMLLIElement>())
  const listId = useId()
  const earlierToggle = useRef<HTMLButtonElement>(null)

  /** Brings a Note of this timeline into view, dropping the filters that hide it. */
  function goToNote(noteId: number) {
    const target = notes.data?.find((note) => note.id === noteId)
    if (target && !passesFilters(target, chosen)) flushSync(() => setPressed([]))
    const element = noteElements.current.get(noteId)
    element?.focus()
    element?.scrollIntoView({ block: 'nearest' })
  }

  function toggleEarlier() {
    if (!showEarlier) return setShowEarlier(true)
    // As with Show less: the list shrinks below the button, which is kept in view.
    flushSync(() => setShowEarlier(false))
    earlierToggle.current?.scrollIntoView({ block: 'nearest' })
  }

  return (
    // The columns are minmax(0, 1fr), so that a long line of code scrolls in its block.
    <section
      aria-label="Timeline"
      style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr)', gap: '0.5rem' }}
    >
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
      {filters.length > 0 && (
        <CategoryFilters
          filters={filters}
          chosen={chosen}
          comments={(comments.data?.comments.length ?? 0) > 0}
          onChange={setPressed}
        />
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
            gridTemplateColumns: 'minmax(0, 1fr)',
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
                column={column}
                projectId={projectId}
                repo={repo}
                whole={whole}
                reportUnsaved={reportUnsaved}
                filteredOut={!passesFilters(entry.note, chosen)}
                onGoToNote={goToNote}
                itemRef={(element) => {
                  noteElements.current.set(entry.note.id, element!)
                  return () => void noteElements.current.delete(entry.note.id)
                }}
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
                <ClampedBody lines={TIMELINE_LINES} whole={whole}>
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
      <NoteForm taskId={taskId} column={column} reportUnsaved={reportUnsaved} />
    </section>
  )
}

/**
 * One Note: its number and Category, who wrote it and when, marked as only in cdeck, with Edit,
 * the Superseded mark and Delete. A Superseded one is folded to one line that a press opens.
 */
function NoteItem({
  note,
  column,
  projectId,
  repo,
  whole,
  reportUnsaved,
  filteredOut,
  onGoToNote,
  itemRef,
}: {
  note: Note
  column: ColumnName
  projectId: number
  repo?: string
  whole: boolean
  reportUnsaved?: UnsavedText['report']
  /** The filters pressed leave it out. It shows all the same while you write in it. */
  filteredOut: boolean
  onGoToNote: (noteId: number) => void
  itemRef: Ref<HTMLLIElement>
}) {
  const [editing, setEditing] = useState(false)
  const [marking, setMarking] = useState(false)
  const edit = useEditNote()
  const remove = useDeleteNote()
  const current = useMarkNote(projectId)
  const superseded = note.superseded !== null
  // Whether you folded or opened a Superseded Note; until then it is folded, unless all shows.
  const [unfolded, setUnfolded] = useState<boolean | null>(null)
  const open = !superseded || (unfolded ?? whole) || editing || marking
  // The body of a folded Note is made when first opened, and then kept.
  const [shown, setShown] = useState(open)
  if (open && !shown) setShown(true)
  const bodyId = useId()

  // The control to give the focus once it is there, after the one that had it has gone.
  const focusNext = useRef<'toggle' | 'edit' | 'mark' | null>(null)
  const [, redraw] = useReducer((times: number) => times + 1, 0)
  const toggle = useRef<HTMLButtonElement>(null)
  const editButton = useRef<HTMLButtonElement>(null)
  const markButton = useRef<HTMLButtonElement>(null)
  useLayoutEffect(() => {
    if (!focusNext.current) return
    const target = { toggle, edit: editButton, mark: markButton }[focusNext.current].current
    if (!target) return // not there yet: the Note as marked is still on its way
    focusNext.current = null
    target.focus()
  })

  function focusOn(control: 'toggle' | 'edit' | 'mark') {
    focusNext.current = control
    redraw()
  }

  function confirmDelete() {
    const back = comingBackSentence(note.supersedes, note.task_id)
    if (window.confirm(`Delete this Note?${back}`)) remove.mutate(note.id)
  }

  function marked() {
    setMarking(false)
    setUnfolded(false)
    focusOn('toggle')
  }

  function markCurrent() {
    if (current.isPending) return
    current.mutate(
      { id: note.id, by: { current: true } },
      {
        onSuccess: () => {
          setUnfolded(null)
          focusOn('mark')
        },
      },
    )
  }

  return (
    <li
      ref={itemRef}
      tabIndex={-1}
      data-superseded={superseded || undefined}
      hidden={filteredOut && !editing && !marking}
      className="comment note"
      style={{ paddingLeft: '0.5rem' }}
    >
      {superseded && (
        <SupersededLine
          note={note}
          projectId={projectId}
          open={open}
          bodyId={bodyId}
          toggleRef={toggle}
          onToggle={() => setUnfolded(!open)}
          onGoToNote={onGoToNote}
        />
      )}
      <div id={bodyId} hidden={!open}>
        {shown && (
          <>
            <small className="muted" style={{ display: 'block', overflowWrap: 'anywhere' }}>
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
                {/* The line over a Superseded Note has its number and Category. */}
                {superseded ? 'Note' : `Note ${note.id}`}, only in cdeck
              </span>{' '}
              ·{' '}
              {!superseded && note.category && (
                <>
                  <strong className="note-category">{categoryName(note.category)}</strong> ·{' '}
                </>
              )}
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
                initialCategory={note.category ?? 'plain'}
                label="Edit Note"
                submitLabel="Save Note"
                column={column}
                pending={edit.isPending}
                error={edit.error?.message}
                savedNote="The Note was saved, but"
                reportUnsaved={reportUnsaved}
                onSubmit={({ text, category }, then, from) =>
                  edit.mutate(
                    { id: note.id, text, from, category },
                    { onSuccess: () => then(note) },
                  )
                }
                onDone={() => {
                  edit.reset()
                  setEditing(false)
                  // Marked while you wrote, it folds now, and its Edit with it.
                  focusOn(superseded && !(unfolded ?? whole) ? 'toggle' : 'edit')
                }}
              />
            ) : (
              <>
                <ClampedBody lines={TIMELINE_LINES} whole={whole}>
                  <Markdown text={note.text} projectId={projectId} repo={repo} />
                </ClampedBody>
                {marking ? (
                  <SupersedeForm
                    note={note}
                    projectId={projectId}
                    onMarked={marked}
                    onCancel={() => {
                      setMarking(false)
                      focusOn('mark')
                    }}
                  />
                ) : (
                  <div className="note-actions">
                    <button ref={editButton} type="button" onClick={() => setEditing(true)}>
                      Edit
                    </button>
                    {superseded ? (
                      <button
                        key="current"
                        type="button"
                        onClick={markCurrent}
                        aria-disabled={current.isPending}
                      >
                        {current.isPending ? 'Marking current…' : 'Mark current'}
                      </button>
                    ) : (
                      <button
                        key="superseded"
                        ref={markButton}
                        type="button"
                        onClick={() => {
                          current.reset()
                          setMarking(true)
                        }}
                      >
                        Mark superseded
                      </button>
                    )}
                    <button type="button" onClick={confirmDelete} disabled={remove.isPending}>
                      Delete
                    </button>
                  </div>
                )}
                {current.error && (
                  <p role="alert" style={{ margin: 0, overflowWrap: 'anywhere' }}>
                    Could not mark the Note as current: {current.error.message}
                  </p>
                )}
                {remove.error && (
                  <p role="alert" style={{ margin: 0 }}>
                    Could not delete the Note: {remove.error.message}
                  </p>
                )}
              </>
            )}
          </>
        )}
      </div>
    </li>
  )
}

/** Writing a new Note, which stays in cdeck. */
function NoteForm({
  taskId,
  column,
  reportUnsaved,
}: {
  taskId: number
  column: ColumnName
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
      initialCategory="plain"
      label="New Note"
      submitLabel="Add Note"
      column={column}
      pending={add.isPending}
      error={add.error?.message}
      savedNote="The Note was added, but"
      reportUnsaved={reportUnsaved}
      onSubmit={(note, then) => add.mutate(note, { onSuccess: then })}
      onDone={() => {
        add.reset()
        setOpen(false)
      }}
    />
  )
}

/**
 * A Note's text and Category, to write or to edit, with files to attach, which are uploaded once
 * it is saved.
 * From then on it can't be changed or cancelled.
 */
function NoteEditor({
  initial,
  initialCategory,
  label,
  submitLabel,
  column,
  pending,
  error,
  savedNote,
  reportUnsaved,
  onSubmit,
  onDone,
}: {
  initial: string
  initialCategory: CategoryOrPlain
  label: string
  submitLabel: string
  column: ColumnName
  pending: boolean
  error?: string
  /** Says that the Note is saved, before the files that were not added to it. */
  savedNote: string
  reportUnsaved?: UnsavedText['report']
  /**
   * Saves the Note, and calls `then` with it as saved. `category` is left out where you didn't
   * change it. `from` is the text the edit began with.
   */
  onSubmit: (
    note: { text: string; category?: CategoryOrPlain },
    then: (note: Note) => void,
    from: string,
  ) => void
  onDone: () => void
}) {
  const [text, setText] = useState(initial)
  // `initial` follows live updates; this stays as it was when the editor opened.
  const [from] = useState(initial)
  // Held as the editor opened, so that a Category changed meanwhile is not set back.
  const [categoryFrom] = useState(initialCategory)
  const [category, setCategory] = useState(initialCategory)
  const recategorised = category !== categoryFrom
  const files = useTaskFiles(pending, onDone, 'Note')
  const { chosen, phase, sending } = files
  const writing = phase.at === 'writing'
  const listed = chosen.length > 0
  // Listed files count in every phase: once the Note is saved, they are what is left to lose.
  const unsaved =
    noteUnsaved({ text, initial: from, writing, listed }) || (writing && recategorised)
  useReportUnsaved(unsaved, reportUnsaved)
  // Where nothing asks about unsaved text, as in the Focus view, chosen files are still asked about.
  useLeaveGuard(
    !reportUnsaved && writing && !sending && listed,
    'Leave without the files chosen for the Note?',
  )

  function submit(event: FormEvent) {
    event.preventDefault()
    if (!writing || pending || !text.trim()) return // never a second Note
    files.clearRefusals()
    const uploadTo = (note: Note) => files.uploadTo({ taskId: note.task_id, noteId: note.id })
    onSubmit({ text, category: recategorised ? category : undefined }, uploadTo, from)
  }

  return (
    <form ref={files.form} onSubmit={submit} className="note-form">
      <textarea
        aria-label={label}
        placeholder="Markdown works. A Note stays in cdeck and never goes to GitHub."
        value={text}
        onChange={(e) => setText(e.target.value)}
        readOnly={sending || !writing}
        rows={4}
        autoFocus
      />
      <CategoryField value={category} disabled={sending || !writing} onChange={setCategory} />
      <ChosenFiles files={files} />
      {error && (
        <p role="alert" style={{ margin: 0 }}>
          Could not save the Note: {error}
        </p>
      )}
      <UploadOutcome files={files} savedNote={savedNote} />
      <div className="form-actions">
        {phase.at === 'failed' ? (
          <FailedActions files={files} />
        ) : (
          <>
            <button type="submit" data-variant="primary" disabled={sending || !text.trim()}>
              {submitLabel}
            </button>
            <FileButton files={files} column={column} />
            {writing && (
              <button type="button" disabled={sending && listed} onClick={onDone}>
                Cancel
              </button>
            )}
          </>
        )}
      </div>
      {files.picker.input}
    </form>
  )
}
