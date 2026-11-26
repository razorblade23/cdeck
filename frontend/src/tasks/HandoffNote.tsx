import { useState, type FormEvent } from 'react'
import { useSetHandoffNote, type HandoffNote, type Task } from './api'
import { Elapsed } from './Elapsed'

// The server refuses a longer note.
const MAX_LENGTH = 500

// Marks a note that is only the start of Claude's last reply.
function ExcerptMark() {
  return (
    <em title="The start of Claude's last reply, not a summary" style={{ marginRight: 6 }}>
      Excerpt
    </em>
  )
}

/**
 * A Task's Handoff note and its age, to edit or clear, or to write where there is none. A draft
 * stays with the component, so give it the Task's id as `key` wherever the Task shown can change.
 */
export function HandoffNoteSection({ task }: { task: Pick<Task, 'id' | 'handoff_note'> }) {
  const save = useSetHandoffNote(task.id)
  const [draft, setDraft] = useState<string | null>(null) // null while not editing
  const note = task.handoff_note

  function write(text: string) {
    save.mutate(text, { onSuccess: () => setDraft(null) })
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    if (draft !== null) write(draft)
  }

  function edit(text: string) {
    save.reset()
    setDraft(text)
  }

  function cancel() {
    save.reset()
    setDraft(null)
  }

  return (
    <section aria-label="Handoff note" style={{ display: 'grid', gap: '0.5rem' }}>
      <h3 style={{ fontSize: '0.85rem', margin: 0 }}>
        Handoff note
        {note && (
          <small style={{ marginLeft: 8, fontWeight: 'normal', opacity: 0.7 }}>
            {note.is_excerpt && <ExcerptMark />}
            <Elapsed since={note.at} /> ago
          </small>
        )}
      </h3>
      {draft === null ? (
        <>
          {note && (
            <p style={{ margin: 0, whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>
              {note.text}
            </p>
          )}
          <div style={{ display: 'flex', gap: '0.5rem' }}>
            <button type="button" onClick={() => edit(note?.text ?? '')}>
              {note ? 'Edit note' : 'Write a note'}
            </button>
            {note && (
              <button type="button" onClick={() => write('')} disabled={save.isPending}>
                Clear note
              </button>
            )}
          </div>
        </>
      ) : (
        <form onSubmit={submit} style={{ display: 'grid', gap: '0.5rem' }}>
          <textarea
            aria-label="Handoff note"
            placeholder="Where the work stands, and what to do next"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            maxLength={MAX_LENGTH}
            rows={4}
            autoFocus
          />
          <div style={{ display: 'flex', gap: '0.5rem' }}>
            <button type="submit" disabled={save.isPending}>
              Save note
            </button>
            <button type="button" onClick={cancel}>
              Cancel
            </button>
          </div>
        </form>
      )}
      {save.error && (
        <p role="alert" style={{ color: 'crimson', margin: 0 }}>
          Could not save the note: {save.error.message}
        </p>
      )}
    </section>
  )
}

/** A Handoff note as a Card shows it, cut to two lines. */
export function HandoffNotePreview({ note }: { note: HandoffNote }) {
  return (
    <span
      style={{
        display: '-webkit-box',
        WebkitBoxOrient: 'vertical',
        WebkitLineClamp: 2,
        overflow: 'hidden',
        whiteSpace: 'pre-line',
        marginTop: 4,
        fontSize: '0.85rem',
        opacity: 0.8,
      }}
    >
      {note.is_excerpt && <ExcerptMark />}
      {note.text}
    </span>
  )
}
