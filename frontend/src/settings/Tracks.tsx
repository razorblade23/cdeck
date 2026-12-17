import { useState, type FormEvent } from 'react'
import { IconButton } from '../IconButton'
import { Icon } from '../icons'
import { Panel } from '../page'
import { useAddTrack, useEditTrack, useRemoveTrack, useTracks, type Track } from './api'
import {
  APART,
  grouped,
  MAX_DESCRIPTION,
  MAX_NAME,
  placeBody,
  placeHint,
  placeOf,
  placeOptions,
  typedName,
} from './tracks'

/**
 * The Tracks section of Settings: one list for all Projects, in the size order and apart from it.
 * The four built-in Tracks can only have their description changed; the ones you add have a
 * name, a description and a place, and can be removed while nothing is on them.
 */
export function Tracks() {
  const tracks = useTracks()
  const [adding, setAdding] = useState(false)
  const { inOrder, apart } = grouped(tracks.data ?? [])
  return (
    <Panel
      id="tracks"
      icon="swap"
      title="Tracks"
      description="How much process a Task gets, or what kind of work it is. Triage reads what each Track is for and chooses one. Each Project picks the Workflow a Track runs, in Edit project."
    >
      {tracks.isPending && <p className="panel-empty">Loading…</p>}
      {tracks.error && <p role="alert">Could not load the Tracks: {tracks.error.message}</p>}
      {tracks.data && (
        <>
          <TrackGroup id="tracks-in-order" title="In size order" rows={inOrder} all={tracks.data} />
          <TrackGroup id="tracks-apart" title="Apart from the size order" rows={apart} all={tracks.data} />
          {adding ? (
            <TrackForm all={tracks.data} onDone={() => setAdding(false)} />
          ) : (
            <button className="panel-add" onClick={() => setAdding(true)}>
              <Icon name="plus" />
              Add a Track
            </button>
          )}
        </>
      )}
    </Panel>
  )
}

function TrackGroup(props: { id: string; title: string; rows: Track[]; all: Track[] }) {
  return (
    <section className="skill-group" aria-labelledby={props.id}>
      <h3 id={props.id}>{props.title}</h3>
      <ul className="row-list">
        {props.rows.map((track) => (
          <TrackRow key={track.name} track={track} all={props.all} />
        ))}
      </ul>
    </section>
  )
}

function TrackRow({ track, all }: { track: Track; all: Track[] }) {
  const [editing, setEditing] = useState(false)
  const remove = useRemoveTrack()
  if (editing) {
    return (
      <li className="row-editing">
        <TrackForm all={all} track={track} onDone={() => setEditing(false)} />
      </li>
    )
  }
  return (
    <li className="backend-row">
      <div className="backend-text">
        <span className="setting-label">{track.name}</span>
        <span className="setting-description">{track.description}</span>
        {!track.picked && (
          <span className="setting-description">
            No Project has a Workflow for it, so Triage doesn&apos;t offer it. Pick one in Edit
            project.
          </span>
        )}
      </div>
      <div className="row-actions">
        <IconButton icon="pencil" label="Edit" onClick={() => setEditing(true)} />
        {!track.built_in && (
          <IconButton
            icon="trash"
            variant="danger"
            label="Remove"
            disabled={remove.isPending}
            onClick={() => {
              if (
                window.confirm(
                  `Remove the Track ${track.name}? Projects lose the Workflow they picked for it, and Workflow files that list it by hand become invalid. This cannot be undone.`,
                )
              ) {
                remove.mutate(track.name)
              }
            }}
          />
        )}
      </div>
      {remove.error && (
        <p role="alert" className="row-full">
          {remove.error.message}
        </p>
      )}
    </li>
  )
}

/**
 * Adds a Track, or with `track` edits it: its description and, for an added one, its place. Its
 * name can't change, as Runs and Workflow files refer to it. A refused save keeps what was typed.
 */
function TrackForm(props: { all: Track[]; track?: Track; onDone: () => void }) {
  const editing = props.track
  const [name, setName] = useState('')
  const [description, setDescription] = useState(editing?.description ?? '')
  const [place, setPlace] = useState(editing ? placeOf(props.all, editing.name) : APART)
  const add = useAddTrack()
  const edit = useEditTrack()
  const saving = add.isPending || edit.isPending
  const error = add.error?.message ?? edit.error?.message
  const options = placeOptions(props.all, editing?.name)
  // A place that went away while the form was open, as its Track was removed, is chosen again.
  const chosen = options.some((o) => o.value === place) ? place : APART
  const ids = editing ? `track-${editing.name}` : 'track-new'

  const submit = (e: FormEvent) => {
    e.preventDefault()
    const options = { onSuccess: props.onDone }
    if (editing === undefined) {
      add.mutate({ name, description, place: placeBody(chosen) }, options)
    } else {
      const body = editing.built_in ? { description } : { description, place: placeBody(chosen) }
      edit.mutate({ name: editing.name, body }, options)
    }
  }

  return (
    <form className="inline-form" onSubmit={submit} aria-label={editing ? `Edit ${editing.name}` : 'Add a Track'}>
      {editing ? (
        <span className="setting-label">{editing.name}</span>
      ) : (
        <label className="field">
          <span className="field-label">Name</span>
          <input
            className="field-data"
            value={name}
            onChange={(e) => setName(typedName(e.target.value))}
            maxLength={MAX_NAME}
            pattern="[a-z][a-z0-9-]*"
            autoCapitalize="none"
            autoCorrect="off"
            spellCheck={false}
            aria-describedby={`${ids}-name-hint`}
            required
            autoFocus
          />
          <span className="field-hint" id={`${ids}-name-hint`}>
            Lowercase letters, digits and hyphens, such as design. It can&apos;t be changed later.
          </span>
        </label>
      )}
      <label className="field">
        <span className="field-label">What it is for</span>
        <textarea
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          maxLength={MAX_DESCRIPTION}
          rows={3}
          placeholder="A question about how the interface looks or works, rather than how it is built."
          aria-describedby={`${ids}-description-hint`}
          required
          autoFocus={editing !== undefined}
        />
        <span className="field-hint" id={`${ids}-description-hint`}>
          Triage reads this to choose a Track. {description.length}/{MAX_DESCRIPTION}
        </span>
      </label>
      {!editing?.built_in && (
        <label className="field">
          <span className="field-label">Place</span>
          <select
            value={chosen}
            onChange={(e) => setPlace(e.target.value)}
            aria-describedby={`${ids}-place-hint`}
          >
            {options.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
          <span className="field-hint" id={`${ids}-place-hint`}>
            {placeHint(chosen)}
            {editing && ' A changed place applies to later moves.'}
          </span>
        </label>
      )}
      {error && <p role="alert">{error}</p>}
      <div className="form-actions">
        <button type="submit" data-variant="primary" disabled={saving}>
          {editing ? (saving ? 'Saving…' : 'Save') : saving ? 'Adding…' : 'Add Track'}
        </button>
        <button type="button" onClick={props.onDone}>
          Cancel
        </button>
      </div>
    </form>
  )
}
