import { useState, type FormEvent } from 'react'
import { useNarrowScreen } from '../layout'
import { hasCaptureButton } from '../headerControls'
import { useTouchInput } from '../touch'
import type { Project } from '../projects/api'
import { PromoteDialog } from './PromoteDialog'
import { useDropIdea, useInbox, useUpdateIdea, type Idea, type InboxFilter } from './api'

type Props = { projects: Project[] }

/** The Inbox: open Ideas across all Projects, newest first, with a Project filter. */
export function Inbox({ projects }: Props) {
  const [filter, setFilter] = useState<InboxFilter>('all')
  const inbox = useInbox(filter)
  const narrow = useNarrowScreen()
  const captureButton = hasCaptureButton(narrow, useTouchInput())

  return (
    <>
      <h1>Inbox</h1>
      <label>
        Show{' '}
        <select
          aria-label="Filter by project"
          style={{ maxWidth: '100%' }}
          value={String(filter)}
          onChange={(e) => {
            const v = e.target.value
            setFilter(v === 'all' || v === 'none' ? v : Number(v))
          }}
        >
          <option value="all">All projects</option>
          <option value="none">No project</option>
          {projects.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
      </label>
      {inbox.isPending && <p>Loading…</p>}
      {inbox.isError && <p role="alert">Could not load the Inbox.</p>}
      {inbox.data && inbox.data.length === 0 && (
        // The phone layout's header has a button for it, and a phone has no key to press.
        <p>Nothing to triage. {captureButton ? 'Tap Capture idea' : 'Press i'} to capture an Idea.</p>
      )}
      <ul
        style={{
          listStyle: 'none',
          padding: 0,
          display: 'grid',
          // Never wider than the screen, however long a Project's name.
          gridTemplateColumns: 'minmax(0, 1fr)',
          gap: 8,
          maxWidth: '40rem',
        }}
      >
        {inbox.data?.map((idea) => (
          <IdeaRow key={idea.id} idea={idea} projects={projects} />
        ))}
      </ul>
    </>
  )
}

function IdeaRow({ idea, projects }: { idea: Idea; projects: Project[] }) {
  const [editing, setEditing] = useState(false)
  const [promoting, setPromoting] = useState(false)
  const drop = useDropIdea(idea.id)

  function confirmDrop() {
    if (window.confirm('Drop this Idea? It leaves the Inbox but is kept.')) drop.mutate()
  }

  return (
    <li className="idea" style={{ padding: '0.5rem' }}>
      {editing ? (
        <EditIdea idea={idea} projects={projects} onDone={() => setEditing(false)} />
      ) : (
        <>
          <p style={{ margin: 0, whiteSpace: 'pre-wrap' }}>{idea.text}</p>
          <small>
            {idea.project_name === null
              ? 'No project'
              : `${idea.project_name}${idea.project_archived ? ' (archived project)' : ''}`}
          </small>
          <div style={{ display: 'flex', gap: 6, marginTop: 6 }}>
            <button onClick={() => setEditing(true)}>Edit</button>
            <button onClick={() => setPromoting(true)}>Promote</button>
            <button onClick={confirmDrop} disabled={drop.isPending}>
              Drop
            </button>
          </div>
          {promoting && (
            <PromoteDialog idea={idea} projects={projects} onClose={() => setPromoting(false)} />
          )}
          {drop.error && (
            <p role="alert" style={{ margin: 0 }}>
              {drop.error.message}
            </p>
          )}
        </>
      )}
    </li>
  )
}

function EditIdea(props: { idea: Idea; projects: Project[]; onDone: () => void }) {
  const update = useUpdateIdea(props.idea.id)
  const narrow = useNarrowScreen()
  const [text, setText] = useState(props.idea.text)
  const [projectId, setProjectId] = useState<number | null>(props.idea.project_id)

  // An archived Project isn't in the switcher list, but the Idea keeps its link until changed.
  const linkedId = props.idea.project_id
  const linkedMissing = linkedId !== null && !props.projects.some((p) => p.id === linkedId)

  function submit(event: FormEvent) {
    event.preventDefault()
    update.mutate({ text, project_id: projectId }, { onSuccess: props.onDone })
  }

  return (
    <form
      onSubmit={submit}
      className={narrow ? 'fits-phone' : undefined}
      style={{ display: 'grid', gap: 6 }}
    >
      <textarea
        aria-label="Idea"
        value={text}
        onChange={(e) => setText(e.target.value)}
        rows={4}
        autoFocus
      />
      <label>
        Project{' '}
        <select
          value={projectId ?? ''}
          onChange={(e) => setProjectId(e.target.value === '' ? null : Number(e.target.value))}
        >
          <option value="">No project</option>
          {linkedMissing && (
            <option value={linkedId}>{props.idea.project_name} (archived)</option>
          )}
          {props.projects.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
      </label>
      {update.error && (
        <p role="alert" style={{ margin: 0 }}>
          {update.error.message}
        </p>
      )}
      <div style={{ display: 'flex', gap: 6 }}>
        <button type="submit" data-variant="primary" disabled={update.isPending}>
          Save
        </button>
        <button type="button" onClick={props.onDone}>
          Cancel
        </button>
      </div>
    </form>
  )
}
