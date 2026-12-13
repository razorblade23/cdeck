import { noDrag } from '../tasks/cardDrag'
import { useDismissTriggerNote, useTriggerNotes } from './api'

/**
 * The notes a dropped label gain left on the Task (ADR-0018): one quiet line each, saying which
 * label was added and why no Run began, until you dismiss it.
 */
export function CardTriggerNotes({ taskId, projectId }: { taskId: number; projectId: number }) {
  const notes = useTriggerNotes(projectId).data?.get(taskId)
  const dismiss = useDismissTriggerNote()
  if (!notes?.length) return null
  return (
    <>
      {notes.map((note) => (
        <p key={note.id} className="trigger-note">
          <span>{note.message}</span>
          <button
            {...noDrag}
            type="button"
            className="trigger-note-dismiss"
            aria-label="Dismiss note"
            title="Dismiss note"
            disabled={dismiss.isPending && dismiss.variables === note.id}
            onClick={() => dismiss.mutate(note.id)}
          >
            ×
          </button>
        </p>
      ))}
    </>
  )
}
