import { useMutation } from '@tanstack/react-query'
import { useState, type ReactNode } from 'react'
import { useDialogProps } from '../dialogProps'
import { LAYERS } from '../layers'
import { useBackToClose } from '../navigation'
import { useProjects } from '../projects/api'
import { createWorkflowFile, type WorkflowFile } from '../workflows/fileRequests'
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
