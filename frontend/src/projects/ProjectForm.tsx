import { useState, type FormEvent } from 'react'
import { useNarrowScreen } from '../layout'
import { useAllWorkflows } from '../workflows/api'
import { pickerChoices } from '../workflows/trackRun'
import { useParallelSessionsAvailability, type Project } from './api'

export type ProjectFormValues = {
  name: string
  working_dir: string
  github_repo: string | null
  /** Only when editing: a new Project has Parallel Sessions off. */
  parallel_sessions?: boolean
  /** Only when editing: the Workflow picked for Triage and each Track, null for none. */
  track_workflows?: Picks
}

type Picks = Project['track_workflows']

/** Only the picks that changed, so that a stale one left alone never blocks another edit. */
function changedPicks(saved: Picks, picks: Picks): Picks | undefined {
  const changed = PICKERS.filter(([key]) => saved[key] !== picks[key])
  return changed.length === 0
    ? undefined
    : (Object.fromEntries(changed.map(([key]) => [key, picks[key]])) as Picks)
}
const PICKERS = [
  ['triage', 'Triage'],
  ['trivial', 'trivial'],
  ['small', 'small'],
  ['large', 'large'],
] as const

type Props = {
  /** Existing Project when editing; omitted when creating. */
  project?: Project
  submitLabel: string
  pending: boolean
  error: string | null
  onSubmit: (values: ProjectFormValues) => void
  onCancel?: () => void
}

export function ProjectForm({ project, submitLabel, pending, error, onSubmit, onCancel }: Props) {
  const [name, setName] = useState(project?.name ?? '')
  const [workingDir, setWorkingDir] = useState(project?.working_dir ?? '')
  const [githubRepo, setGithubRepo] = useState(project?.github_repo ?? '')
  const [parallelSessions, setParallelSessions] = useState(project?.parallel_sessions ?? false)
  const [picks, setPicks] = useState<Picks>(
    project?.track_workflows ?? { triage: null, trivial: null, small: null, large: null },
  )
  const narrow = useNarrowScreen()

  // The repo being given up on save, if any. Capitalisation alone is not a change.
  const oldRepo = project?.github_repo
  const droppedRepo =
    oldRepo && oldRepo.toLowerCase() !== githubRepo.trim().toLowerCase() ? oldRepo : null

  function handleSubmit(event: FormEvent) {
    event.preventDefault()
    onSubmit({
      name,
      working_dir: workingDir,
      github_repo: githubRepo.trim() === '' ? null : githubRepo.trim(),
      parallel_sessions: project ? parallelSessions : undefined,
      track_workflows: project ? changedPicks(project.track_workflows, picks) : undefined,
    })
  }

  return (
    <form
      onSubmit={handleSubmit}
      className={narrow ? 'fits-phone' : undefined}
      style={{ display: 'grid', gap: '0.75rem', maxWidth: '28rem' }}
    >
      <label>
        Name
        <input value={name} onChange={(e) => setName(e.target.value)} required autoFocus />
      </label>
      <label>
        Working directory (absolute path)
        <input
          value={workingDir}
          onChange={(e) => setWorkingDir(e.target.value)}
          placeholder="/home/me/code/my-repo"
          required
        />
      </label>
      <label>
        GitHub repo (optional, owner/name)
        <input
          value={githubRepo}
          onChange={(e) => setGithubRepo(e.target.value)}
          placeholder="owner/name"
        />
      </label>
      {droppedRepo && (
        <p role="status" className="warning" style={{ margin: 0 }}>
          Saving unlinks {droppedRepo}: this Project&apos;s Linked Tasks become Local Tasks, and its
          dismissed Issues and Sync status are forgotten.
        </p>
      )}
      {project && (
        <ParallelSessionsSwitch
          projectId={project.id}
          on={parallelSessions}
          onChange={setParallelSessions}
        />
      )}
      {project && <TrackPickers project={project} picks={picks} onChange={setPicks} />}
      {error && (
        <p role="alert" style={{ margin: 0 }}>
          {error}
        </p>
      )}
      <div style={{ display: 'flex', gap: '0.5rem' }}>
        <button type="submit" data-variant="primary" disabled={pending}>
          {submitLabel}
        </button>
        {onCancel && (
          <button type="button" onClick={onCancel}>
            Cancel
          </button>
        )}
      </div>
    </form>
  )
}

/**
 * The Parallel Sessions switch. It can't be turned on while the saved working directory is not in a
 * git repository, but it can always be turned off.
 */
function ParallelSessionsSwitch(props: {
  projectId: number
  on: boolean
  onChange: (on: boolean) => void
}) {
  const availability = useParallelSessionsAvailability(props.projectId)
  const reason = availability.data?.unavailable_reason
  return (
    <div style={{ display: 'grid', gap: '0.25rem' }}>
      <label>
        <input
          type="checkbox"
          checked={props.on}
          disabled={!props.on && !availability.data?.available}
          onChange={(e) => props.onChange(e.target.checked)}
        />{' '}
        Parallel Sessions
      </label>
      <small>Each Task&apos;s Sessions run in a Worktree of its own, on its own branch.</small>
      {availability.data && !availability.data.available && (
        <small role="status" className="warning" style={{ overflowWrap: 'anywhere' }}>
          Unavailable for the saved working directory: {reason}
        </small>
      )}
      {availability.error && (
        <small role="alert">
          Could not check whether Parallel Sessions is available: {availability.error.message}
        </small>
      )}
    </div>
  )
}

/**
 * The Workflow each of Triage and the Tracks runs, picked together: one picker each, listing only
 * the valid Workflows that name the Project. `human` has none, as it runs no Workflow.
 */
function TrackPickers(props: { project: Project; picks: Picks; onChange: (picks: Picks) => void }) {
  const all = useAllWorkflows()
  return (
    <fieldset style={{ display: 'grid', gap: '0.5rem' }}>
      <legend>Workflow per Track</legend>
      <small>
        <strong>▷ Run</strong> on a Card begins the Workflow picked for its Track, or for Triage
        while it is untriaged. A Task on the human Track runs none.
      </small>
      {props.project.track_pick_warning && (
        <small role="alert" style={{ whiteSpace: 'pre-line' }}>
          {props.project.track_pick_warning} Saving a changed pick clears this.
        </small>
      )}
      {all.error && <small role="alert">{all.error.message}</small>}
      {PICKERS.map(([key, label]) => (
        <label key={key}>
          {label}
          <select
            value={props.picks[key] ?? ''}
            disabled={all.data === undefined}
            onChange={(e) => props.onChange({ ...props.picks, [key]: e.target.value || null })}
          >
            <option value="">(none: blocks Runs on this Track)</option>
            {pickerChoices(all.data ?? [], props.project.name, props.picks[key] ?? null).map((w) => (
              <option key={w.id} value={w.id}>
                {w.name}
              </option>
            ))}
          </select>
        </label>
      ))}
    </fieldset>
  )
}
