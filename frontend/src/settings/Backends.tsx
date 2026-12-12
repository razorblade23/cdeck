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
    <section aria-labelledby="backends">
      <h2 id="backends">Backends</h2>
      <p>
        Local model servers, such as Ollama, that a Model step may name with{' '}
        <code>backend: name</code>. A Model step that names none runs on Claude. A Workflow that
        names a Backend that is not set here is invalid.
      </p>
      {backends.error && <p role="alert">Could not load the Backends: {backends.error.message}</p>}
      {backends.data && (
        <>
          {backends.data.backends.length === 0 && <p>No Backends.</p>}
          <ul style={{ listStyle: 'none', padding: 0, display: 'grid', gap: '1rem' }}>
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
            <button onClick={() => setAdding(true)}>Add a Backend</button>
          )}
          <LocalCap cap={backends.data.local_cap} />
          <ActivityLines
            chosen={backends.data.activity_backend ?? null}
            names={backends.data.backends.map((b) => b.name)}
          />
        </>
      )}
    </section>
  )
}

function BackendRow({ backend }: { backend: Backend }) {
  const [editing, setEditing] = useState(false)
  const remove = useRemoveBackend()
  if (editing) {
    return (
      <li>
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
    <li style={{ overflowWrap: 'anywhere' }}>
      <strong>{backend.name}</strong>
      <div className="muted">
        {backend.address} · {backend.model} · context {backend.context_size}
      </div>
      <button onClick={() => setEditing(true)}>Edit</button>{' '}
      <button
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
      >
        Remove
      </button>
      {remove.error && <p role="alert">Could not remove it: {remove.error.message}</p>}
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
    <form onSubmit={submit} style={{ display: 'grid', gap: '0.5rem' }}>
      <label>
        Name
        <input value={fields.name} onChange={set('name')} required />
      </label>
      <label>
        Address
        <input value={fields.address} onChange={set('address')} required />
      </label>
      <label>
        Model
        <input value={fields.model} onChange={set('model')} required />
      </label>
      <label>
        Context size
        <input value={fields.contextSize} onChange={set('contextSize')} inputMode="numeric" />
      </label>
      {error && <p role="alert">{error}</p>}
      <div>
        <button type="submit" disabled={saving}>
          {props.submitLabel}
        </button>{' '}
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
    <p>
      <label>
        Local Attempts at once{' '}
        <input
          type="number"
          min={1}
          value={value}
          style={{ width: '5rem' }}
          onChange={(e) => {
            const next = Number(e.target.value)
            if (Number.isInteger(next) && next >= 1) set.mutate(next)
          }}
        />
      </label>
      {set.error && <span role="alert"> Could not save it: {set.error.message}</span>}
    </p>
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
    <p>
      <label>
        Activity lines{' '}
        <select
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
      <span className="muted">
        {' '}
        A one-line summary of what a running Agent step is doing, shown on the Run page and the
        Desk. It is made by this Backend, at most once a minute for each step, and never on
        Claude. What the Agent says and does goes to this Backend.
      </span>
      {set.error && <span role="alert"> Could not save it: {set.error.message}</span>}
    </p>
  )
}
