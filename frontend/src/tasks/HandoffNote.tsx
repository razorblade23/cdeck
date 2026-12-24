import { useMemo, useState, useSyncExternalStore, type FormEvent } from 'react'
import { useAgentName } from '../agents/api'
import { Icon, type IconName } from '../icons'
import { Markdown } from '../markdown/Markdown'
import { flattenMarkdown } from '../markdown/markdown'
import { useProjectRepo } from '../projects/api'
import { useSetHandoffNote, type HandoffNote, type Task } from './api'
import { Elapsed } from './Elapsed'
import { isDraftChanged, type NoteDrafts } from './noteDrafts'

// The server refuses a longer note.
const MAX_LENGTH = 500

// Marks a note that is only the start of the Agent's last reply.
function ExcerptMark({ agentKey }: { agentKey: string }) {
  const agent = useAgentName(agentKey)
  return (
    <em title={`The start of ${agent}'s last reply, not a summary`} style={{ marginRight: 6 }}>
      Excerpt
    </em>
  )
}

/**
 * A Task's Handoff note and its age, to edit or clear, or to write where there is none. A draft is
 * kept in `drafts`, from which it comes back should this be unmounted meanwhile. A note that has
 * changed since the draft was begun is shown beside it. Give this the Task's id as `key` wherever
 * the Task shown can change.
 */
export function HandoffNoteSection({
  task,
  drafts,
  headingIcon,
}: {
  task: Pick<Task, 'id' | 'project_id' | 'handoff_note' | 'agent'>
  drafts: NoteDrafts
  /** Leads the heading, as those of the Task panel are. */
  headingIcon?: IconName
}) {
  const repo = useProjectRepo(task.project_id)
  const draft = useSyncExternalStore(drafts.subscribe, () => drafts.get(task.id))
  const save = useSetHandoffNote(task.id, saved)
  // Only an editor the user opens just now takes the keys, not one that comes back with a draft.
  const [begunHere, setBegunHere] = useState(false)
  const note = task.handoff_note
  const changedMeanwhile =
    draft !== undefined &&
    !save.isPending &&
    (note?.text !== draft.from?.text || note?.at !== draft.from?.at)

  /** The editor closes on a save, unless more has been typed while it was under way. */
  function saved(savedTask: Task, text: string) {
    const current = drafts.get(task.id)
    if (!current) return
    drafts.set(
      task.id,
      current.text === text ? undefined : { text: current.text, from: savedTask.handoff_note },
    )
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    if (!draft) return
    // Saving what was not changed would only replace a note that has arrived meanwhile.
    if (!isDraftChanged(draft)) drafts.set(task.id, undefined)
    else save.mutate(draft.text)
  }

  function edit() {
    save.reset()
    setBegunHere(true)
    drafts.set(task.id, { text: note?.text ?? '', from: note })
  }

  function cancel() {
    save.reset()
    drafts.set(task.id, undefined)
  }

  return (
    <section aria-label="Handoff note" style={{ display: 'grid', gap: '0.5rem' }}>
      <h3 className="panel-heading">
        {headingIcon && <Icon name={headingIcon} />}
        Handoff note
        {note && (
          <small className="muted" style={{ marginLeft: 8, fontWeight: 'normal' }}>
            {note.is_excerpt && <ExcerptMark agentKey={task.agent} />}
            <Elapsed since={note.at} /> ago
          </small>
        )}
      </h3>
      {draft === undefined ? (
        <>
          {note && <NoteText text={note.text} projectId={task.project_id} repo={repo} />}
          <div style={{ display: 'flex', gap: '0.5rem' }}>
            <button type="button" onClick={edit}>
              {note ? 'Edit note' : 'Write a note'}
            </button>
            {note && (
              <button type="button" onClick={() => save.mutate('')} disabled={save.isPending}>
                Clear note
              </button>
            )}
          </div>
        </>
      ) : (
        <form onSubmit={submit} style={{ display: 'grid', gap: '0.5rem' }}>
          {changedMeanwhile && (
            <div role="status">
              {note ? (
                <>
                  The note has changed while you were editing. Saving your changes replaces this:
                  <NoteText text={note.text} projectId={task.project_id} repo={repo} />
                </>
              ) : (
                'The note has been cleared while you were editing.'
              )}
            </div>
          )}
          <textarea
            aria-label="Handoff note"
            placeholder="Where the work stands, and what to do next"
            value={draft.text}
            onChange={(e) => drafts.set(task.id, { ...draft, text: e.target.value })}
            maxLength={MAX_LENGTH}
            rows={4}
            autoFocus={begunHere}
          />
          <div style={{ display: 'flex', gap: '0.5rem' }}>
            <button type="submit" data-variant="primary" disabled={save.isPending}>
              Save note
            </button>
            <button type="button" onClick={cancel}>
              Cancel
            </button>
          </div>
        </form>
      )}
      {save.error && (
        <p role="alert" style={{ margin: 0 }}>
          Could not save the note: {save.error.message}
        </p>
      )}
    </section>
  )
}

function NoteText({ text, projectId, repo }: { text: string; projectId: number; repo?: string }) {
  return <Markdown text={text} projectId={projectId} repo={repo} />
}

/** A Handoff note as a Card shows it, cut to two lines. */
export function HandoffNotePreview({ note, agent }: { note: HandoffNote; agent: string }) {
  const preview = useMemo(() => flattenMarkdown(note.text), [note.text])
  return (
    <span
      className="handoff-preview"
      style={{
        display: '-webkit-box',
        WebkitBoxOrient: 'vertical',
        WebkitLineClamp: 2,
        overflow: 'hidden',
        whiteSpace: 'pre-line',
        marginTop: 4,
      }}
    >
      {note.is_excerpt && <ExcerptMark agentKey={agent} />}
      {preview}
    </span>
  )
}
