import { useState } from 'react'
import { IconButton } from '../IconButton'
import { PartPicker } from '../projects/TracksEditor'
import { useProjects } from '../projects/api'
import { choicesWith } from '../projects/tracksEditor'
import { useRunSummaries, useTrackPicks } from '../workflows/api'
import { trackRunButton } from '../workflows/trackRun'
import { useClearAssessment, useSetAssessment, type Task } from './api'
import {
  assessmentDraft,
  assessmentRequest,
  assessmentText,
  cardAssessment,
  overrideRefusal,
  toggleArea,
  trackLabel,
  trackSourceText,
  trackState,
  WAITS_FOR_DISPATCH,
  type AssessmentDraft,
} from './track'

const EFFORTS = ['trivial', 'small', 'large']

/**
 * A Card's Assessment (Kind · Effort · Areas) and the Track it leads to, with the control to set,
 * change or clear the Assessment, which is disabled, with the reason, while the Task has an
 * unfinished Run. The Track follows from the Project's rules and can't be set. A reason comes from
 * an Agent's output or your own words, and is shown as text only. The chip's colour is the state of
 * the Task's latest Run, as its Run line says it, or that the Assessment waits for your Dispatch.
 */
export function TrackControl({
  task,
  offersRun,
}: {
  task: Task
  /** Whether the Card has `▷ Run`, without which nothing waits for your Dispatch. */
  offersRun: boolean
}) {
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState<AssessmentDraft>(() => assessmentDraft(task))
  const set = useSetAssessment(task.id)
  const clear = useClearAssessment(task.id)
  const picks = useTrackPicks(task.project_id)
  const project = useProjects().data?.find((p) => p.id === task.project_id)
  const kindNames = (project?.kinds ?? []).map((kind) => kind.name)
  const areaNames = (project?.areas ?? []).map((area) => area.name)
  const refusal = overrideRefusal(task)
  const latest = useRunSummaries(task.project_id).data?.get(task.id)?.state
  const state = trackState(task, latest, offersRun)
  // Said once: the state comes first in the tooltip.
  const source = trackSourceText(
    state.words === WAITS_FOR_DISPATCH ? { ...task, track_awaits_dispatch: false } : task,
  )
  const card = cardAssessment(task)
  const run = trackRunButton(
    task,
    picks.data?.find((entry) => entry.task_id === task.id),
  )

  function open() {
    // The form starts from the Assessment as it is now, not as it was when the Card first showed.
    if (!editing) {
      setDraft(assessmentDraft(task))
      set.reset()
      clear.reset()
    }
    setEditing(!editing)
  }
  const edit = (change: Partial<AssessmentDraft>) => setDraft({ ...draft, ...change })

  const form = refusal === null && editing && (
    <form
      aria-label="Assessment"
      className="card-expand track-form"
      onSubmit={(event) => {
        event.preventDefault()
        set.mutate(assessmentRequest(draft, areaNames), { onSuccess: () => setEditing(false) })
      }}
    >
      <div className="track-form-pair">
        <label className="field">
          <span className="field-label">Kind</span>
          <select
            value={draft.kind}
            disabled={project === undefined}
            onChange={(event) => edit({ kind: event.target.value })}
          >
            {choicesWith(kindNames, [draft.kind]).map((choice) => (
              <option key={choice} value={choice}>
                {choice}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span className="field-label">Effort</span>
          <select value={draft.effort} onChange={(event) => edit({ effort: event.target.value })}>
            {EFFORTS.map((choice) => (
              <option key={choice} value={choice}>
                {choice}
              </option>
            ))}
          </select>
        </label>
      </div>
      <PartPicker
        legend="Areas"
        choices={areaNames}
        selected={draft.areas}
        onToggle={(name) => edit({ areas: toggleArea(draft.areas, areaNames, name) })}
        empty="This Project has no Areas."
        unticked="None"
      />
      <label className="field">
        <span className="field-label">Reason (optional)</span>
        <input value={draft.reason} onChange={(event) => edit({ reason: event.target.value })} />
      </label>
      <div className="track-form-buttons">
        <button type="submit" disabled={set.isPending}>
          {set.isPending ? 'Saving…' : 'Save Assessment'}
        </button>
        {task.kind !== null && (
          <button
            type="button"
            disabled={clear.isPending}
            onClick={() => clear.mutate(undefined, { onSuccess: () => setEditing(false) })}
          >
            {clear.isPending ? 'Clearing…' : 'Clear Assessment'}
          </button>
        )}
        <button type="button" onClick={() => setEditing(false)}>
          Cancel
        </button>
      </div>
      {(set.error || clear.error) && (
        <small role="alert">
          {(set.error ?? clear.error)?.message}
        </small>
      )}
    </form>
  )

  const detail =
    [state.words, assessmentText(task), card?.rule, source, refusal ?? 'Change the Assessment…']
      .filter(Boolean)
      .join('. ') || null
  return (
    <>
      <IconButton
        label={`Track: ${trackLabel(task)}`}
        detail={detail}
        disabled={refusal !== null}
        tone={state.tone}
        expanded={refusal === null ? editing : undefined}
        onClick={open}
      >
        <span className="chip-name">{trackLabel(task)}</span>
        {state.tone === 'running' && <span className="chip-light" aria-hidden="true" />}
      </IconButton>
      {(card || (run.offered && run.refusalReason)) && (
        <div className="card-expand card-assessment">
          {card && (
            <span>
              {card.assessment}
              {card.rule && <span className="muted"> → {card.rule}</span>}
            </span>
          )}
          {run.offered && run.refusalReason && (
            <small className="muted">{run.refusalReason}</small>
          )}
        </div>
      )}
      {form}
    </>
  )
}
