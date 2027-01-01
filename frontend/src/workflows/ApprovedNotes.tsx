import { leftOutNoteLine, noteHeading } from './approvedNotes'
import type { ApprovedTaskText } from './api'

/** The Notes of a Task's text as a Run holds them. A Superseded one is folded to a line, as no
 * Step is given it. */
export function ApprovedNotes({ notes }: { notes: ApprovedTaskText['notes'] }) {
  return notes?.map((note, index) =>
    note.superseded_by ? (
      <details key={`note-${index}`} className="run-comment" aria-label="Superseded Note">
        <summary>
          <small className="muted">{leftOutNoteLine(note)}</small>
        </summary>
        <pre className="run-plain">{note.text}</pre>
      </details>
    ) : (
      <figure key={`note-${index}`} className="run-comment" aria-label="Note">
        <figcaption>{noteHeading(note)}</figcaption>
        <pre className="run-plain">{note.text}</pre>
      </figure>
    ),
  )
}
