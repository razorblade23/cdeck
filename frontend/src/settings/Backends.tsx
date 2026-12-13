import { useState } from 'react'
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
import { backendBody, EMPTY_BACKEND, type BackendFields } from './backendForm'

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

function BackendRow({ backend }: { backend: Backend }) {
  const [editing, setEditing] = useState(false)
  const remove = useRemoveBackend()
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
        <span className="setting-label">{backend.name}</span>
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
  const [fields, setFields] = useState(props.initial)
  const [problem, setProblem] = useState<string | null>(null)
  const add = useAddBackend()
  const edit = useEditBackend()
  const saving = add.isPending || edit.isPending
  const error = problem ?? add.error?.message ?? edit.error?.message
  const set = (key: keyof BackendFields) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setFields({ ...fields, [key]: e.target.value })

  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    const body = backendBody(fields)
    if (typeof body === 'string') return setProblem(body)
    setProblem(null)
    const options = { onSuccess: props.onDone }
    if (props.original === undefined) add.mutate(body, options)
    else edit.mutate({ name: props.original, body }, options)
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
      </div>
    </form>
  )
}

/** How many Attempts on local Backends may run at once. It is saved at once. */
function LocalCap({ cap }: { cap: number }) {
  const set = useSetLocalCap()
  const value = set.isPending && set.variables !== undefined ? set.variables : cap
  return (
    <div className="setting-item">
      <label className="setting-row">
        <span className="setting-text">
          <span className="setting-label">Local Attempts at once</span>
        </span>
        <input
          type="number"
          aria-label="Local Attempts at once"
          min={1}
          value={value}
          className="number-field"
          onChange={(e) => {
            const next = Number(e.target.value)
            if (Number.isInteger(next) && next >= 1) set.mutate(next)
          }}
        />
      </label>
      {set.error && <p role="alert">Could not save it: {set.error.message}</p>}
    </div>
  )
}

/**
 * Activity lines: a one-line summary of what a running Agent step is doing, made by the Backend
 * chosen here, which stays Off until one is. It is saved at once.
 */
function ActivityLines({ chosen, names }: { chosen: string | null; names: string[] }) {
  const set = useSetActivityBackend()
  const value = set.isPending && set.variables !== undefined ? set.variables : chosen
  return (
    <div className="setting-item">
      <label className="setting-row">
        <span className="setting-text">
          <span className="setting-label">Activity lines</span>
          <span className="setting-description">
            A one-line summary of what a running Agent step is doing, shown on the Run page and the
            Desk. It is made by this Backend, at most once a minute for each step, and never on
            Claude. What the Agent says and does goes to this Backend.
          </span>
        </span>
        <select
          aria-label="Activity lines"
          value={value ?? ''}
          onChange={(e) => set.mutate(e.target.value === '' ? null : e.target.value)}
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
