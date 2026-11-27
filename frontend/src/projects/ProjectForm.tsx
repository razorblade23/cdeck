import { useState, type FormEvent } from 'react'
import { useNarrowScreen } from '../layout'
import { useParallelSessionsAvailability, type Project } from './api'

export type ProjectFormValues = {
  name: string
  working_dir: string
  github_repo: string | null
  /** Only when editing: a new Project has Parallel Sessions off. */
  parallel_sessions?: boolean
}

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
        <p role="status" style={{ color: 'darkorange', margin: 0 }}>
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
      {error && (
        <p role="alert" style={{ color: 'crimson', margin: 0 }}>
          {error}
        </p>
      )}
      <div style={{ display: 'flex', gap: '0.5rem' }}>
        <button type="submit" disabled={pending}>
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
        <small role="status" style={{ overflowWrap: 'anywhere' }}>
          Unavailable for the saved working directory: {reason}
        </small>
      )}
      {availability.error && (
        <small role="alert" style={{ color: 'crimson' }}>
          Could not check whether Parallel Sessions is available: {availability.error.message}
        </small>
      )}
    </div>
  )
}
