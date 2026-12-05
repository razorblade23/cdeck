import { useMutation } from '@tanstack/react-query'
import { useState, type ReactNode } from 'react'
import { ApiError } from '../api/client'
import { useDialogProps } from '../dialogProps'
import { LAYERS } from '../layers'
import { useBackToClose } from '../navigation'
import { useProjects } from '../projects/api'
import { createWorkflowFile, type WorkflowFile } from '../workflows/fileRequests'

/** A small form over the page that makes, renames or copies a Workflow file. */
function FileDialog({
  title,
  submitLabel,
  ready,
  pending,
  onSubmit,
  onCancel,
  children,
}: {
  title: string
  submitLabel: string
  ready: boolean
  pending: boolean
  onSubmit: () => void
  onCancel: () => void
  children: ReactNode
}) {
  const { className = '', style } = useDialogProps()
  useBackToClose(onCancel)

  return (
    <dialog
      open
      aria-label={title}
      className={`file-dialog ${className}`}
      style={{ ...style, zIndex: LAYERS.fileDialog }}
    >
      <form
        className="run-stack"
        onSubmit={(e) => {
          e.preventDefault()
          if (ready && !pending) onSubmit()
        }}
      >
        <h2 className="run-heading">{title}</h2>
        {children}
        <div className="run-row">
          <button type="submit" data-variant="primary" disabled={!ready || pending}>
            {submitLabel}
          </button>
          <button type="button" onClick={onCancel}>
            Cancel
          </button>
        </div>
      </form>
    </dialog>
  )
}

function NameField({
  value,
  extension,
  onChange,
}: {
  value: string
  extension: string
  onChange: (value: string) => void
}) {
  return (
    <label>
      File name, without <code>{extension}</code>
      <input
        autoFocus
        value={value}
        spellCheck={false}
        autoCapitalize="off"
        autoComplete="off"
        autoCorrect="off"
        onChange={(e) => onChange(e.target.value)}
      />
    </label>
  )
}

/** A new file, with a minimal valid Workflow for the Projects chosen. */
export function NewWorkflowDialog({
  onCreated,
  onCancel,
}: {
  onCreated: (id: string) => void
  onCancel: () => void
}) {
  const projects = useProjects()
  const [name, setName] = useState('')
  const [chosen, setChosen] = useState<string[]>([])
  const create = useMutation({
    mutationFn: createWorkflowFile,
    onSuccess: (written) => onCreated(written.id),
  })

  return (
    <FileDialog
      title="New Workflow"
      submitLabel="Create"
      ready={name !== '' && chosen.length > 0}
      pending={create.isPending}
      onSubmit={() => create.mutate({ id: name, projects: chosen })}
      onCancel={onCancel}
    >
      <NameField value={name} extension=".yaml" onChange={setName} />
      <fieldset className="run-stack">
        <legend>Projects</legend>
        {projects.data?.length === 0 && <span className="muted">There are no Projects yet.</span>}
        {projects.data?.map((p) => (
          <label key={p.id} className="file-choice">
            <input
              type="checkbox"
              checked={chosen.includes(p.name)}
              onChange={(e) =>
                setChosen(
                  e.target.checked ? [...chosen, p.name] : chosen.filter((n) => n !== p.name),
                )
              }
            />
            {p.name}
          </label>
        ))}
      </fieldset>
      {create.error && (
        <span role="alert" className="workflow-problem">
          {create.error.message}
        </span>
      )}
    </FileDialog>
  )
}

/**
 * Asks for the name to rename or copy a file to, and does it with `run`. `onReload` is offered
 * where that was refused because the file has changed on disk.
 */
export function FileNameDialog({
  title,
  submitLabel,
  initial,
  current,
  extension,
  note,
  confirm,
  run,
  onDone,
  onReload,
  onCancel,
}: {
  title: string
  submitLabel: string
  initial: string
  /** A name that would change nothing, so can't be sent. */
  current: string
  extension: string
  note: string
  /** Whether to go on, asking you if there is something to lose. */
  confirm: () => boolean
  run: (name: string) => Promise<WorkflowFile>
  onDone: (id: string) => void
  onReload: () => void
  onCancel: () => void
}) {
  const [name, setName] = useState(initial)
  const send = useMutation({ mutationFn: run, onSuccess: (written) => onDone(written.id) })
  const changed = send.error instanceof ApiError && send.error.reason === 'file_changed'

  return (
    <FileDialog
      title={title}
      submitLabel={submitLabel}
      ready={name !== '' && name !== current}
      pending={send.isPending}
      onSubmit={() => {
        if (confirm()) send.mutate(name)
      }}
      onCancel={onCancel}
    >
      <p className="muted">{note}</p>
      <NameField value={name} extension={extension} onChange={setName} />
      {send.error && (
        <div className="run-stack" role="alert">
          <span className="workflow-problem">{send.error.message}</span>
          {changed && (
            <div className="run-row">
              <button
                type="button"
                onClick={() => {
                  onCancel()
                  onReload()
                }}
              >
                Reload
              </button>
            </div>
          )}
        </div>
      )}
    </FileDialog>
  )
}
