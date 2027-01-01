import { useId, useState, type FormEvent, type Ref } from 'react'
import { Icon } from '../icons'
import { openTaskInCdeck } from './taskOpening'
import { useMarkNote, type Note } from './api'
import {
  categoryName,
  isCdecksCategory,
  OFFERED_CATEGORIES,
  type CategoryOrPlain,
} from './noteCategory'
import { parseSuperseder, supersededBy } from './noteMarks'

/** The chips that narrow a timeline to Notes of some Categories; with none pressed it shows all. */
export function CategoryFilters({
  filters,
  chosen,
  comments,
  onChange,
}: {
  filters: readonly CategoryOrPlain[]
  chosen: readonly CategoryOrPlain[]
  /** Whether there are Comments, which have no Category and so are left out while filtering. */
  comments: boolean
  onChange: (chosen: CategoryOrPlain[]) => void
}) {
  return (
    <>
      <div className="note-filters" role="group" aria-label="Filter Notes by Category">
        {filters.map((filter) => (
          <button
            key={filter}
            type="button"
            className="label-filter-chip"
            aria-pressed={chosen.includes(filter)}
            onClick={() =>
              onChange(
                chosen.includes(filter)
                  ? chosen.filter((one) => one !== filter)
                  : [...chosen, filter],
              )
            }
          >
            {categoryName(filter)}
          </button>
        ))}
      </div>
      {chosen.length > 0 && (
        <p role="status" className="muted note-filters-notice">
          Showing only {chosen.map(categoryName).join(', ')} Notes
          {comments && ', and no Comments'}.
        </p>
      )}
    </>
  )
}

/**
 * The one line a Superseded Note is folded to: a press opens the Note under it, and what replaced
 * it is a link.
 */
export function SupersededLine({
  note,
  projectId,
  open,
  bodyId,
  toggleRef,
  onToggle,
  onGoToNote,
}: {
  note: Note
  projectId: number
  open: boolean
  bodyId: string
  toggleRef: Ref<HTMLButtonElement>
  onToggle: () => void
  onGoToNote: (noteId: number) => void
}) {
  const by = supersededBy(note)!
  const what = [
    `Note ${note.id}`,
    ...(note.category ? [categoryName(note.category)] : []),
    'superseded by',
  ].join(' · ')
  return (
    <div className="note-superseded">
      <button
        ref={toggleRef}
        type="button"
        className="quiet-button note-superseded-toggle"
        aria-label={`${what} ${by.name}`}
        aria-expanded={open}
        aria-controls={bodyId}
        onClick={onToggle}
      >
        <Icon name="chevronDown" className="fold-chevron" />
        {what}
      </button>
      <button
        type="button"
        className="task-reference"
        onClick={() =>
          'noteId' in by
            ? onGoToNote(by.noteId)
            : openTaskInCdeck({ projectId, taskId: by.taskId })
        }
      >
        {by.name}
      </button>
    </div>
  )
}

/** Saying which Note or Task supersedes this Note, in place of its buttons. */
export function SupersedeForm({
  note,
  projectId,
  onMarked,
  onCancel,
}: {
  note: Note
  projectId: number
  onMarked: () => void
  onCancel: () => void
}) {
  const mark = useMarkNote(projectId)
  const [typed, setTyped] = useState('')
  const [unreadable, setUnreadable] = useState(false)
  const hintId = useId()

  function submit(event: FormEvent) {
    event.preventDefault()
    if (mark.isPending) return
    const by = parseSuperseder(typed)
    mark.reset()
    setUnreadable(!by)
    if (by) mark.mutate({ id: note.id, by }, { onSuccess: onMarked })
  }

  const error = unreadable
    ? 'Give a Note’s number, such as 245, or a Task’s, such as T-99.'
    : mark.error && `Could not mark the Note: ${mark.error.message}`

  return (
    <form className="note-form" onSubmit={submit}>
      <label className="note-field">
        Superseded by
        <input
          value={typed}
          onChange={(e) => setTyped(e.target.value)}
          readOnly={mark.isPending}
          placeholder="245 or T-99"
          aria-describedby={hintId}
          autoComplete="off"
          autoFocus
        />
      </label>
      <small id={hintId} className="muted">
        A Note’s number, or a Task of this Project.
      </small>
      {error && (
        <p role="alert" style={{ margin: 0, overflowWrap: 'anywhere' }}>
          {error}
        </p>
      )}
      <div className="form-actions">
        <button type="submit" data-variant="primary" aria-disabled={mark.isPending || !typed.trim()}>
          {mark.isPending ? 'Marking…' : 'Mark'}
        </button>
        <button type="button" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  )
}

/**
 * The Category of a new or edited Note. cdeck's own two are not offered, and a Note that has one
 * is only told so: it keeps it.
 */
export function CategoryField({
  value,
  disabled,
  onChange,
}: {
  value: CategoryOrPlain
  disabled: boolean
  onChange: (value: CategoryOrPlain) => void
}) {
  if (isCdecksCategory(value)) {
    return (
      <p className="muted" style={{ margin: 0 }}>
        Category: {categoryName(value)}, which only cdeck gives. The Note keeps it.
      </p>
    )
  }
  return (
    <label className="note-field">
      Category
      <select
        value={value}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value as CategoryOrPlain)}
      >
        {OFFERED_CATEGORIES.map((category) => (
          <option key={category} value={category}>
            {categoryName(category)}
          </option>
        ))}
      </select>
    </label>
  )
}
