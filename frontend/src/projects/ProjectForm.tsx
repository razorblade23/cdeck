import { useState, type FormEvent } from 'react'
import { useNarrowScreen } from '../layout'
import type { Project } from './api'

export type ProjectFormValues = { name: string; working_dir: string; github_repo: string | null }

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
