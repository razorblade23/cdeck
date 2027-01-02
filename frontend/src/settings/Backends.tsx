import { useId, useState } from 'react'
import {
  useAddBackend,
  useBackends,
  useEditBackend,
  useRemoveBackend,
  useSetActivityBackend,
  useSetLocalCap,
  type Backend,
} from './api'
import { IconButton } from '../IconButton'
import { Icon } from '../icons'
import { Panel } from '../page'
import { useLeaveGuard } from '../workflows/useLeaveGuard'
import { backendBody, EMPTY_BACKEND, isBackendChanged, type BackendFields } from './backendForm'
import { Mark } from './MarkArea'
import { localCapRefusal } from './numberField'
import { useNumberField } from './useNumberField'
import { useMarking, useSavedMark } from './useSavedMark'

/**
 * The Backends section of Settings: the local model servers a Model step may name, each with an
 * address, a model and a context size. They are kept in cdeck's settings and never in a Workflow
 * file. Renaming or removing one makes the Workflows that name it invalid.
 */
export function Backends() {
  const backends = useBackends()
  const [adding, setAdding] = useState(false)
  return (
    <Panel
      id="backends"
      icon="server"
      title="Backends"
      description={
        <>
          Local model servers, such as Ollama, that a Model step may name with{' '}
          <code>backend: name</code>. A Model step that names none runs on Claude. A Workflow that
          names a Backend that is not set here is invalid.
        </>
      }
    >
      {backends.error && <p role="alert">Could not load the Backends: {backends.error.message}</p>}
      {backends.data && (
        <>
          {backends.data.backends.length === 0 && !adding && (
            <p className="panel-empty">No Backends.</p>
          )}
          <ul className="row-list" hidden={backends.data.backends.length === 0}>
            {backends.data.backends.map((backend) => (
              <BackendRow key={backend.name} backend={backend} />
            ))}
          </ul>
          {adding ? (
            <BackendForm
              initial={EMPTY_BACKEND}
              submitLabel="Add Backend"
              onDone={() => setAdding(false)}
            />
          ) : (
            <button className="panel-add" onClick={() => setAdding(true)}>
              <Icon name="plus" />
              Add a Backend
            </button>
          )}
          <div className="row-list">
            <LocalCap cap={backends.data.local_cap} />
            <ActivityLines
              chosen={backends.data.activity_backend ?? null}
              names={backends.data.backends.map((b) => b.name)}
            />
          </div>
        </>
      )}
    </Panel>
  )
}

/** A Backend as a control of the page, whose row says it was saved. */
const backendControl = (name: string) => ({ id: `backend:${name}`, name: `Backend ${name}` })

function BackendRow({ backend }: { backend: Backend }) {
  const [editing, setEditing] = useState(false)
  const remove = useRemoveBackend()
  const mark = useSavedMark(backendControl(backend.name))
  if (editing) {
    return (
      <li className="row-editing">
        <BackendForm
          original={backend.name}
          initial={{
            name: backend.name,
            address: backend.address,
            model: backend.model,
            contextSize: String(backend.context_size),
          }}
          submitLabel="Save"
          onDone={() => setEditing(false)}
        />
      </li>
    )
  }
  return (
    <li className="backend-row">
      <div className="backend-text">
        <span className="setting-name setting-name-tight">
          <span className="setting-label">{backend.name}</span>
          <Mark saved={mark.saved} />
        </span>
        <span className="backend-meta">
          <span className="field-data">{backend.address}</span>
          <span className="field-data">{backend.model}</span>
          <span>context {backend.context_size}</span>
        </span>
      </div>
      <div className="row-actions">
        <IconButton icon="pencil" label="Edit" onClick={() => setEditing(true)} />
        <IconButton
          icon="trash"
          variant="danger"
          label="Remove"
          disabled={remove.isPending}
          onClick={() => {
          if (
            window.confirm(
              `Remove the Backend ${backend.name}? Workflows that name it become invalid.`,
            )
          ) {
            mark.begin() // its row goes, so there is nowhere to say it was saved
            remove.mutate(backend.name)
          }
          }}
        />
      </div>
      {remove.error && (
        <p role="alert" className="row-full">
          Could not remove it: {remove.error.message}
        </p>
      )}
    </li>
  )
}

/** Adds a Backend, or with `original` replaces the one of that name, which it may rename. */
function BackendForm(props: {
  initial: BackendFields
  original?: string
  submitLabel: string
  onDone: () => void
}) {
  const [opened] = useState(props.initial)
  const [fields, setFields] = useState(opened)
  const [problem, setProblem] = useState<string | null>(null)
  const add = useAddBackend()
  const edit = useEditBackend()
  const saving = add.isPending || edit.isPending
  const marking = useMarking()
  const changed = isBackendChanged(fields, opened)
  useLeaveGuard(changed)
  const error = problem ?? add.error?.message ?? edit.error?.message
  const set = (key: keyof BackendFields) => (e: React.ChangeEvent<HTMLInputElement>) =>
{
    setFields({ ...fields, [key]: e.target.value })
    marking.clear()
  }

  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    const body = backendBody(fields)
    if (typeof body === 'string') return setProblem(body)
    setProblem(null)
    const saved = marking.begin()
    const save =
      props.original === undefined
        ? add.mutateAsync(body)
        : edit.mutateAsync({ name: props.original, body })
    // Not `onSuccess`, which a form gone by then is never told of: a renamed Backend gets a new row.
    save.then(
      () => {
        props.onDone()
        saved(backendControl(body.name))
      },
      () => {}, // refused: the mutation holds why
    )
  }

  return (
    <form onSubmit={submit} className="inline-form">
      <div className="fields fields-2">
        <label className="field">
          <span className="field-label">Name</span>
          <input value={fields.name} onChange={set('name')} required />
        </label>
        <label className="field">
          <span className="field-label">Address</span>
          <input className="field-data" value={fields.address} onChange={set('address')} required />
        </label>
        <label className="field">
          <span className="field-label">Model</span>
          <input className="field-data" value={fields.model} onChange={set('model')} required />
        </label>
        <label className="field">
          <span className="field-label">Context size</span>
          <input value={fields.contextSize} onChange={set('contextSize')} inputMode="numeric" />
        </label>
      </div>
      {error && <p role="alert">{error}</p>}
      <div className="form-actions">
        <button type="submit" data-variant="primary" disabled={saving}>
          <Icon name="check" />
          {props.submitLabel}
        </button>
        <button type="button" onClick={props.onDone}>
          Cancel
        </button>
        <span className="form-words" role="status">
          {changed && !saving && 'Unsaved changes'}
        </span>
      </div>
    </form>
  )
}

/** How many Attempts on local Backends may run at once. Saved as you leave the field or press Enter. */
function LocalCap({ cap }: { cap: number }) {
  const label = 'Local Attempts at once'
  const markId = useId()
  const field = useNumberField({
    control: { id: 'local-cap', name: label },
    saved: cap,
    set: useSetLocalCap(),
    refusal: localCapRefusal,
  })
  return (
    <form className="setting-item" {...field.form}>
      <label className="setting-row">
        <span className="setting-text">
          <span className="setting-name">
            <span className="setting-label">{label}</span>
            <Mark id={markId} {...field.mark} />
          </span>
        </span>
        <input
          {...field.input}
          aria-label={label}
          aria-describedby={field.mark.unsaved ? markId : undefined}
          aria-invalid={field.error ? true : undefined}
          min={1}
          className="number-field"
        />
      </label>
      {field.error && <p role="alert">Could not save it: {field.error}</p>}
    </form>
  )
}

/**
 * Activity lines: a one-line summary of what a running Agent step is doing, made by the Backend
 * chosen here, which stays Off until one is. It is saved at once.
 */
function ActivityLines({ chosen, names }: { chosen: string | null; names: string[] }) {
  const set = useSetActivityBackend()
  const mark = useSavedMark({ id: 'activity-lines', name: 'Activity lines' })
  const value = set.isPending && set.variables !== undefined ? set.variables : chosen
  return (
    <div className="setting-item">
      <label className="setting-row">
        <span className="setting-text">
          <span className="setting-name">
            <span className="setting-label">Activity lines</span>
            <Mark saved={mark.saved} />
          </span>
          <span className="setting-description">
            A one-line summary of what a running Agent step is doing, shown on the Run page and the
            Desk. It is made by this Backend, at most once a minute for each step, and never on
            Claude. What the Agent says and does goes to this Backend.
          </span>
        </span>
        <select
          aria-label="Activity lines"
          value={value ?? ''}
          onChange={(e) =>
            set.mutate(e.target.value === '' ? null : e.target.value, { onSuccess: mark.begin() })
          }
        >
          <option value="">Off</option>
          {names.map((name) => (
            <option key={name} value={name}>
              {name}
            </option>
          ))}
        </select>
      </label>
      {set.error && <p role="alert">Could not save it: {set.error.message}</p>}
    </div>
  )
}
