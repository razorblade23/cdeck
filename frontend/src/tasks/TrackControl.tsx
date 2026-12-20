import { useState } from 'react'
import { IconButton } from '../IconButton'
import { useProjects } from '../projects/api'
import { useKinds } from '../settings/api'
import { useClearAssessment, useSetAssessment, type Task } from './api'
import { assessmentText, offersTrackOverride, trackLabel, trackSourceText } from './track'

const EFFORTS = ['trivial', 'small', 'large']

/**
 * A Card's Assessment and the Track it leads to, with the control to set, change or clear the
 * Assessment, which is offered only while the Task has no unfinished Run. The Track follows from
 * the Project's rules and can't be set. The reason comes from an Agent's output or your own
 * words, and is shown as text only.
 */
export function TrackControl({ task }: { task: Task }) {
  const [editing, setEditing] = useState(false)
  const [kind, setKind] = useState(task.kind ?? 'technical')
  const [effort, setEffort] = useState(task.effort ?? 'small')
  const [areas, setAreas] = useState<string[]>(task.areas)
  const [reason, setReason] = useState('')
  const set = useSetAssessment(task.id)
  const clear = useClearAssessment(task.id)
  const kinds = useKinds()
  const projectAreas = useProjects().data?.find((p) => p.id === task.project_id)?.areas ?? []
  const source = trackSourceText(task)
  const assessment = assessmentText(task)

  const form = offersTrackOverride(task) && editing && (
    <form
      className="card-expand track-form"
      onSubmit={(event) => {
        event.preventDefault()
        set.mutate(
          { kind, effort, areas, reason: reason.trim() || null },
          { onSuccess: () => setEditing(false) },
        )
      }}
    >
      <select
        aria-label="Kind"
        value={kind}
        disabled={kinds.data === undefined}
        onChange={(event) => setKind(event.target.value)}
      >
        {(kinds.data ?? [{ name: kind }]).map((choice) => (
          <option key={choice.name} value={choice.name}>
            {choice.name}
          </option>
        ))}
      </select>
      <select
        aria-label="Effort"
        value={effort}
        onChange={(event) => setEffort(event.target.value)}
      >
        {EFFORTS.map((choice) => (
          <option key={choice} value={choice}>
            {choice}
          </option>
        ))}
      </select>
      {projectAreas.length > 0 && (
        <fieldset>
          <legend>Areas</legend>
          {projectAreas.map((area) => (
            <label key={area.name} title={area.description}>
              <input
                type="checkbox"
                checked={areas.includes(area.name)}
                onChange={(event) =>
                  setAreas(
                    event.target.checked
                      ? [...areas, area.name]
                      : areas.filter((name) => name !== area.name),
                  )
                }
              />{' '}
              {area.name}
            </label>
          ))}
        </fieldset>
      )}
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
        {task.kind !== null && (
          <button
            type="button"
            disabled={clear.isPending}
            onClick={() => clear.mutate(undefined, { onSuccess: () => setEditing(false) })}
          >
            Clear
          </button>
        )}
        <button type="button" onClick={() => setEditing(false)}>
          Cancel
        </button>
      </div>
      {(set.error || clear.error) && <small role="alert">{(set.error ?? clear.error)?.message}</small>}
    </form>
  )

  // A chip in the Card's action bar, its tooltip saying what the Assessment is and where it came
  // from. It opens the form under the bar, while the Assessment can be set.
  const offered = offersTrackOverride(task)
  return (
    <>
      <IconButton
        label={`Track: ${trackLabel(task)}`}
        detail={[assessment, source, offered && 'Set Assessment…'].filter(Boolean).join('. ') || null}
        disabled={!offered}
        // An Assessment that waits for your Dispatch stands out, as its reason is only in the tooltip.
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
