import { useMutation } from '@tanstack/react-query'
import { useRef, useState, type ReactNode } from 'react'
import { useDialogProps } from '../dialogProps'
import { LAYERS } from '../layers'
import { useBackToClose } from '../navigation'
import { useProjects } from '../projects/api'
import { copyName } from '../workflows/copyName'
import {
  createWorkflowFile,
  duplicateWorkflowFile,
  type WorkflowFile,
} from '../workflows/fileRequests'
import { saveRefusal } from '../workflows/saveRefusal'
import { startChoices, type StartChoice } from '../workflows/startingPoints'
import { useNeedWarnings, useStartingPoints } from '../workflows/startingPointsApi'
import { FileRefusal, WideningList } from './Refusals'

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
  autoFocus = true,
  onChange,
}: {
  value: string
  extension: string
  autoFocus?: boolean
  onChange: (value: string) => void
}) {
  return (
    <label>
      File name, without <code>{extension}</code>
      <input
        autoFocus={autoFocus}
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

/**
 * A new file for the Projects chosen, with a minimal valid Workflow or a copy of a Starting point. One
 * with a Grant or a Trigger is made only once you have confirmed what it lists.
 */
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
  const [template, setTemplate] = useState<StartChoice['template']>(null)
  const points = useStartingPoints()
  const starts = startChoices(points.data ?? [])
  const chosenProjects = projects.data?.filter((p) => chosen.includes(p.name)) ?? []
  const warnings = useNeedWarnings(
    points.data?.find((point) => point.id === template),
    chosenProjects,
  )
  const create = useMutation({
    mutationFn: createWorkflowFile,
    onSuccess: (written) => onCreated(written.id),
  })
  const refusal = create.error && saveRefusal(create.error, {})
  const widening = refusal?.kind === 'widening' ? refusal : null
  // What was listed to be confirmed, or refused, was for what had been filled in then.
  const edited = () => {
    if (!create.isPending) create.reset()
  }

  return (
    <FileDialog
      title="New Workflow"
      submitLabel={widening ? 'Confirm and create' : 'Create'}
      ready={name !== '' && chosen.length > 0}
      pending={create.isPending}
      onSubmit={() =>
        create.mutate({
          id: name,
          projects: chosen,
          template,
          confirm_widening: !!widening,
        })
      }
      onCancel={onCancel}
    >
      <NameField
        value={name}
        extension=".yaml"
        onChange={(value) => {
          setName(value)
          edited()
        }}
      />
      <fieldset className="run-stack">
        <legend>Start from</legend>
        {starts.map((start) => (
          <label key={start.label} className="file-choice start-choice">
            <input
              type="radio"
              name="start"
              checked={template === start.template}
              onChange={() => {
                setTemplate(start.template)
                edited()
              }}
            />
            <span className="start-choice-text">
              <strong>{start.label}</strong>
              <span className="muted">{start.description}</span>
              {start.needs.length > 0 && (
                <span className="muted">Needs: {start.needs.join(', ')}</span>
              )}
            </span>
          </label>
        ))}
        {points.isError && (
          <span className="workflow-problem">The Starting points did not load.</span>
        )}
      </fieldset>
      <fieldset className="run-stack">
        <legend>Projects</legend>
        {projects.data?.length === 0 && <span className="muted">There are no Projects yet.</span>}
        {projects.data?.map((p) => (
          <label key={p.id} className="file-choice">
            <input
              type="checkbox"
              checked={chosen.includes(p.name)}
              onChange={(e) => {
                setChosen(
                  e.target.checked ? [...chosen, p.name] : chosen.filter((n) => n !== p.name),
                )
                edited()
              }}
            />
            {p.name}
          </label>
        ))}
      </fieldset>
      {warnings.length > 0 && (
        <ul className="start-warnings" aria-label="Needs not met">
          {warnings.map((warning) => (
            <li key={warning}>{warning}</li>
          ))}
          <li className="muted">The file is created anyway; set these up afterwards.</li>
        </ul>
      )}
      {refusal && (
        <div className="run-stack" role="alert">
          <span className="workflow-problem">
            {widening ? `Not created yet: ${refusal.message}` : create.error?.message}
          </span>
          {widening && <WideningList changes={widening.changes} />}
        </div>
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
  const send = useMutation({
    mutationFn: run,
    onSuccess: (written) => onDone(written.id),
  })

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
        <FileRefusal
          error={send.error}
          onReload={() => {
            onCancel()
            onReload()
          }}
        />
      )}
    </FileDialog>
  )
}

/**
 * Copies a file for one Project: the copy names only that one. Where the file doesn't name it, what
 * the copy gives it is listed, and the copy is made once you have confirmed that.
 */
export function CopyToProjectDialog({
  file,
  version,
  dirty,
  confirm,
  onDone,
  onReload,
  onCancel,
}: {
  file: WorkflowFile
  /** The version last read or saved: a file changed on disk since is not copied. */
  version: string
  dirty: boolean
  /** Whether to go on, asking you if there is something to lose. */
  confirm: () => boolean
  onDone: (id: string) => void
  onReload: () => void
  onCancel: () => void
}) {
  const projects = useProjects()
  const [project, setProject] = useState<string | null>(null)
  const [typed, setTyped] = useState<string | null>(null)
  const name = typed ?? (project === null ? '' : copyName(file.id, project))
  // Once you have agreed to lose your changes, confirming the copy doesn't ask again.
  const agreed = useRef(false)
  const send = useMutation({
    mutationFn: (vars: Parameters<typeof duplicateWorkflowFile>[1]) =>
      duplicateWorkflowFile(file.id, vars),
    onSuccess: (written) => onDone(written.id),
  })
  const refusal = send.error && saveRefusal(send.error, {})
  // What was listed is confirmed only for the Project and name it was listed for.
  const current = send.variables?.project === project && send.variables?.new_id === name
  const widening = current && refusal?.kind === 'widening' ? refusal : null
  const edited = () => {
    if (!send.isPending) send.reset()
  }

  return (
    <FileDialog
      title={`Copy ${file.file_name} to a Project`}
      submitLabel={widening ? 'Confirm and copy' : 'Copy'}
      ready={project !== null && name !== '' && name !== file.id}
      pending={send.isPending}
      onSubmit={() => {
        if (dirty && !agreed.current) {
          if (!confirm()) return
          agreed.current = true
        }
        send.mutate({ new_id: name, project, version, confirm_widening: !!widening })
      }}
      onCancel={onCancel}
    >
      <p className="muted">
        The file is copied as it is saved, for that Project only, and the copy's Trigger, if it has
        one, is switched off. This file and the Project's Tracks stay as they are, so pick the copy
        in the Project's Tracks.
      </p>
      <fieldset className="run-stack">
        <legend>Project</legend>
        {projects.isPending && <span className="muted">Loading…</span>}
        {projects.isError && (
          <span className="workflow-problem" role="alert">
            The Projects did not load.
          </span>
        )}
        {projects.data?.length === 0 && <span className="muted">There are no Projects yet.</span>}
        {projects.data?.map((p) => (
          <label key={p.id} className="file-choice">
            <input
              type="radio"
              name="copy-project"
              checked={project === p.name}
              onChange={() => {
                setProject(p.name)
                edited()
              }}
            />
            {p.name}
          </label>
        ))}
      </fieldset>
      <NameField
        value={name}
        extension={file.file_name.slice(file.id.length)}
        autoFocus={false}
        onChange={(value) => {
          setTyped(value)
          edited()
        }}
      />
      {widening ? (
        <div className="run-stack" role="alert">
          <span className="workflow-problem">Not copied yet: {widening.message}</span>
          <WideningList changes={widening.changes} />
        </div>
      ) : (
        send.error &&
        refusal?.kind !== 'widening' && (
          <FileRefusal
            error={send.error}
            onReload={() => {
              onCancel()
              onReload()
            }}
          />
        )
      )}
    </FileDialog>
  )
}
