import { useState } from 'react'
import { IconButton } from '../IconButton'
import { Icon } from '../icons'
import { Panel } from '../page'
import { useAddKind, useEditKind, useKinds, useRemoveKind, type Kind } from './api'
import {
  canRemoveKind,
  EMPTY_KIND,
  KIND_DESCRIPTION_MAX,
  kindAddBody,
  kindDescription,
} from './kinds'

/**
 * The Kinds section of Settings: the one list of Kinds for all Projects, each with what it is
 * for, which Triage reads. `technical` and `human` are built in: their descriptions can change,
 * and they can't be removed. A Kind that a Task's Assessment or a Project's Track uses can't be
 * removed either, and the refusal says who uses it.
 */
export function Kinds() {
  const kinds = useKinds()
  const [adding, setAdding] = useState(false)
  return (
    <Panel
      id="kinds"
      icon="target"
      title="Kinds"
      description={
        <>
          What kind of work a Task is, such as <code>technical</code> or <code>design</code>. Triage
          chooses one for each Task by its description, and a Project&apos;s Tracks may route by it.
          All Projects share this list.
        </>
      }
    >
      {kinds.error && <p role="alert">Could not load the Kinds: {kinds.error.message}</p>}
      {kinds.data && (
        <>
          <ul className="row-list">
            {kinds.data.map((kind) => (
              <KindRow key={kind.name} kind={kind} />
            ))}
          </ul>
          {adding ? (
            <AddKind onDone={() => setAdding(false)} />
          ) : (
            <button className="panel-add" onClick={() => setAdding(true)}>
              <Icon name="plus" />
              Add a Kind
            </button>
          )}
        </>
      )}
    </Panel>
  )
}

function KindRow({ kind }: { kind: Kind }) {
  const [editing, setEditing] = useState(false)
  const remove = useRemoveKind()
  if (editing) {
    return (
      <li className="row-editing">
        <EditKind kind={kind} onDone={() => setEditing(false)} />
      </li>
    )
  }
  return (
    <li className="backend-row">
      <div className="backend-text">
        <span className="setting-label">
          {kind.name}
          {kind.built_in && <span className="field-optional kind-built-in">Built in</span>}
        </span>
        <span className="kind-description">{kind.description}</span>
      </div>
      <div className="row-actions">
        <IconButton
          icon="pencil"
          label="Edit description"
          detail={kind.name}
          onClick={() => setEditing(true)}
        />
        {canRemoveKind(kind) && (
          <IconButton
            icon="trash"
            variant="danger"
            label="Remove"
            detail={kind.name}
            disabled={remove.isPending}
            onClick={() => {
              if (
                window.confirm(
                  `Remove the Kind ${kind.name}? It is refused while a Task or a Track uses it.`,
                )
              ) {
                remove.mutate(kind.name)
              }
            }}
          />
        )}
      </div>
      {remove.error && (
        <p role="alert" className="row-full">
          Could not remove it: {remove.error.message}
        </p>
      )}
    </li>
  )
}

function AddKind({ onDone }: { onDone: () => void }) {
  const [fields, setFields] = useState(EMPTY_KIND)
  const [problem, setProblem] = useState<string | null>(null)
  const add = useAddKind()
  const error = problem ?? add.error?.message
  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    const body = kindAddBody(fields)
    if (typeof body === 'string') return setProblem(body)
    setProblem(null)
    add.mutate(body, { onSuccess: onDone })
  }
  return (
    <form onSubmit={submit} className="inline-form">
      <div className="fields">
        <label className="field">
          <span className="field-label">Name</span>
          <input
            className="field-data"
            value={fields.name}
            onChange={(e) => setFields({ ...fields, name: e.target.value })}
            placeholder="design"
            required
          />
          <span className="field-hint">
            Lowercase letters, digits and hyphens, starting with a letter, up to 24 characters.
          </span>
        </label>
        <DescriptionField
          value={fields.description}
          onChange={(description) => setFields({ ...fields, description })}
        />
      </div>
      {error && <p role="alert">{error}</p>}
      <div className="form-actions">
        <button type="submit" data-variant="primary" disabled={add.isPending}>
          <Icon name="check" />
          Add Kind
        </button>
        <button type="button" onClick={onDone}>
          Cancel
        </button>
      </div>
    </form>
  )
}

function EditKind({ kind, onDone }: { kind: Kind; onDone: () => void }) {
  const [description, setDescription] = useState(kind.description)
  const [problem, setProblem] = useState<string | null>(null)
  const edit = useEditKind()
  const error = problem ?? edit.error?.message
  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    const body = kindDescription(description)
    if (typeof body === 'string') return setProblem(body)
    setProblem(null)
    edit.mutate({ name: kind.name, ...body }, { onSuccess: onDone })
  }
  return (
    <form onSubmit={submit} className="inline-form">
      <div className="fields">
        <DescriptionField
          label={`Description of ${kind.name}`}
          value={description}
          onChange={setDescription}
        />
      </div>
      {error && <p role="alert">{error}</p>}
      <div className="form-actions">
        <button type="submit" data-variant="primary" disabled={edit.isPending}>
          <Icon name="check" />
          Save
        </button>
        <button type="button" onClick={onDone}>
          Cancel
        </button>
      </div>
    </form>
  )
}

function DescriptionField(props: {
  value: string
  onChange: (description: string) => void
  label?: string
}) {
  return (
    <label className="field">
      <span className="field-label">{props.label ?? 'Description'}</span>
      <textarea
        value={props.value}
        onChange={(e) => props.onChange(e.target.value)}
        rows={3}
        maxLength={KIND_DESCRIPTION_MAX}
        required
      />
      <span className="field-hint">
        What the Kind is for, so that Triage can tell when a Task is one. Up to{' '}
        {KIND_DESCRIPTION_MAX} characters.
      </span>
    </label>
  )
}
