import { useState } from 'react'
import { placeLabel } from '../workflows/movePlaces'
import { movePositions, moveStepTo, type StepReads } from '../workflows/stepMove'
import type { Reshaped } from '../workflows/stepOps'
import type { TreeStep } from '../workflows/stepTree'
import { FieldProblem } from './Fields'

/** A button that lists the places the Step may be moved to, a warning on those that break a reference. */
export function MoveTo({
  step,
  text,
  reading,
  disabled,
  reshape,
}: {
  step: TreeStep
  text: string
  /** Which Steps read which, from the latest check. */
  reading: StepReads
  disabled: boolean
  reshape: (shaped: Reshaped) => string | null
}) {
  const [choosing, setChoosing] = useState(false)
  const [reason, setReason] = useState<string | null>(null)
  const places = choosing ? movePositions(text, step.path, reading) : []
  return (
    <div className="step-add">
      <button
        type="button"
        aria-expanded={choosing}
        disabled={disabled}
        onClick={() => {
          setReason(null)
          setChoosing(!choosing)
        }}
      >
        Move to…
      </button>
      {choosing && places.length === 0 && <small className="muted">There is nowhere else to put it.</small>}
      {places.length > 0 && (
        <div className="move-places" role="group" aria-label="Where to move the Step">
          {places.map((place) => (
            <button
              key={`${place.list.join('.')}:${place.index}`}
              type="button"
              className="move-place"
              disabled={disabled}
              onClick={() => {
                const failed = reshape(moveStepTo(text, step.path, place.list, place.index))
                setReason(failed)
                if (failed === null) setChoosing(false)
              }}
            >
              <span>{placeLabel(place)}</span>
              {place.warning && <small className="workflow-problem">{place.warning}</small>}
            </button>
          ))}
        </div>
      )}
      <FieldProblem reason={reason} />
    </div>
  )
}
