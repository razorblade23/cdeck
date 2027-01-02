import type { Task } from './api'
import { noDrag } from './cardDrag'
import { IssueStillOpen } from './IssueStillOpen'
import { parentNotes, underParent } from './parentCard'
import { StateMarkers } from './StateMarkers'

/**
 * What a Card adds for the tree and for its state: on a Child Task in Now, a button naming the
 * Parent Task it is under, which opens it; the row of state markers (Claimed, how far the Child
 * Tasks are or their Runs, what is going on below); and, on a Parent Task, what it says about where
 * it stands. Not that it is Blocked, which the lock beside the title says. Nothing for a Task with none of these. The same
 * in the phone layout, where it wraps.
 */
export function ParentCardPart({
  task,
  onOpenParent,
}: {
  task: Task
  /** Open the Parent Task in the panel. */
  onOpenParent: () => void
}) {
  const under = underParent(task)
  const notes = parentNotes(task)
  return (
    <div className="card-part parent-card-part">
      {under && (
        <button
          type="button"
          {...noDrag}
          className="card-under"
          title={`Open ${under.number} ${under.title}`}
          onClick={onOpenParent}
        >
          <span className="card-under-prefix">Under</span>
          <span className="task-number">{under.number}</span>
          <span className="card-under-title">{under.title}</span>
        </button>
      )}
      <StateMarkers task={task} hideBlocked />
      {notes.map((note) => (
        <small key={note.kind} className="card-parent-note" data-kind={note.kind}>
          {note.text}
        </small>
      ))}
      <IssueStillOpen task={task} />
    </div>
  )
}
