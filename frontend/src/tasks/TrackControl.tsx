import { useState } from 'react'
import { IconButton } from '../IconButton'
import { useSetTrack, type Task } from './api'
import { useTracks } from '../settings/api'
import { offersTrackOverride, trackChoices, trackLabel, trackSourceText } from './track'

/**
 * A Card's Track and where it came from, with the control to set, change or clear it, which is
 * offered only while the Task has no unfinished Run. The reason comes from an Agent's output or
 * your own words, and is shown as text only.
 */
export function TrackControl({ task }: { task: Task }) {
  const [editing, setEditing] = useState(false)
  const [track, setTrack] = useState<NonNullable<Task['track']>>(task.track ?? 'small')
  const [reason, setReason] = useState('')
  const set = useSetTrack(task.id)
  const tracks = useTracks()
  const source = trackSourceText(task)

  const save = (next: Task['track'], why: string | null) =>
    set.mutate({ track: next, reason: why }, { onSuccess: () => setEditing(false) })

  const form = offersTrackOverride(task) && editing && (
    <form
      className="card-expand track-form"
      onSubmit={(event) => {
        event.preventDefault()
        save(track, reason.trim() || null)
      }}
    >
      <select
        aria-label="Track"
        value={track}
        disabled={tracks.data === undefined}
        onChange={(event) => setTrack(event.target.value)}
      >
        {trackChoices(tracks.data, track).map((choice) => (
          <option key={choice} value={choice}>
            {choice}
          </option>
        ))}
      </select>
      <input
        aria-label="Reason (optional)"
        placeholder="Reason (optional)"
        value={reason}
        onChange={(event) => setReason(event.target.value)}
      />
      <div style={{ display: 'flex', gap: '0.3rem', flexWrap: 'wrap' }}>
        <button type="submit" disabled={set.isPending}>
          Set
        </button>
        {task.track !== null && (
          <button type="button" disabled={set.isPending} onClick={() => save(null, null)}>
            Clear
          </button>
        )}
        <button type="button" onClick={() => setEditing(false)}>
          Cancel
        </button>
      </div>
      {set.error && <small role="alert">{set.error.message}</small>}
    </form>
  )

  // A chip in the Card's action bar, its tooltip saying where the Track came from. It opens the
  // form under the bar, while the Track can be set.
  const offered = offersTrackOverride(task)
  return (
    <>
      <IconButton
        label={`Track: ${trackLabel(task)}`}
        detail={[source, offered && 'Set Track…'].filter(Boolean).join('. ') || null}
        disabled={!offered}
        // A Track that waits for your Dispatch stands out, as its reason is only in the tooltip.
        marked={task.track_awaits_dispatch}
        expanded={offered ? editing : undefined}
        onClick={() => setEditing(!editing)}
      >
        {trackLabel(task)}
      </IconButton>
      {form}
    </>
  )
}
