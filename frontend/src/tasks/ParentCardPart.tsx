import { Icon } from '../icons'
import type { Task } from './api'
import { progressText } from './childTasks'
import { insideMarkers, parentNotes, underParent } from './parentCard'

/**
 * What a Card adds for the tree: on a Parent Task, how many of its Child Tasks are in Done and
 * what is going on anywhere below it, each marker saying what it means in its tooltip; on a Child
 * Task in Now, the Parent Task it is under. Nothing for a Task outside the tree. The same in the
 * phone layout, where it wraps.
 */
export function ParentCardPart({ task }: { task: Task }) {
  const progress = progressText(task)
  const under = underParent(task)
  const markers = insideMarkers(task)
  const notes = parentNotes(task)
  if (!progress && !under) return null
  return (
    <div className="card-part parent-card-part">
      {under && <small className="card-under">{under}</small>}
      {progress && (
        <>
          <small className="card-progress" title={`${progress} Child Tasks are in Done`}>
            {progress}
          </small>
          {markers.map((marker) => (
            <small
              key={marker.kind}
              className="card-inside"
              data-kind={marker.kind}
              title={marker.meaning}
            >
              <Icon name={marker.icon} />
              {marker.count}
              <span className="sr-only">{marker.meaning}</span>
            </small>
          ))}
          {notes.map((note) => (
            <small key={note.kind} className="card-parent-note" data-kind={note.kind}>
              {note.text}
            </small>
          ))}
        </>
      )}
    </div>
  )
}
