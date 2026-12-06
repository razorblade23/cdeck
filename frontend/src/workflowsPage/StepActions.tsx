import { useState } from 'react'
import { addStep, deleteStep, deletionWarning, moveStep, type Reshaped } from '../workflows/stepOps'
import type { TreeStep } from '../workflows/stepTree'
import { AddStep } from './AddStep'
import type { Source } from './fields'

/** Make a change to the shape of the Workflow, or give why it isn't made. */
export type Reshape = (shaped: Reshaped) => string | null

/** What can be done to the open Step's place in the Workflow. */
export function StepActions({
  step,
  source,
  last,
  reshape,
}: {
  step: TreeStep
  source: Source
  /** Whether no Step follows it in its list. */
  last: boolean
  reshape: Reshape
}) {
  const [reason, setReason] = useState<string | null>(null)
  const index = step.path.at(-1) as number

  const remove = () => {
    const warning = deletionWarning(step)
    if (warning && !window.confirm(warning)) return
    setReason(reshape(deleteStep(source.text, step.path)))
  }

  return (
    <div className="run-stack step-actions">
      <div className="run-row">
        <button
          type="button"
          disabled={source.readOnly || index === 0}
          onClick={() => setReason(reshape(moveStep(source.text, step.path, -1)))}
        >
          Move up
        </button>
        <button
          type="button"
          disabled={source.readOnly || last}
          onClick={() => setReason(reshape(moveStep(source.text, step.path, 1)))}
        >
          Move down
        </button>
        <button type="button" data-variant="danger" disabled={source.readOnly} onClick={remove}>
          Delete Step
        </button>
      </div>
      <AddStep
        label="Add Step above"
        disabled={source.readOnly}
        onAdd={(kind) => reshape(addStep(source.text, step.path.slice(0, -1), index, kind))}
      />
      {reason && <small className="warning">{reason}</small>}
    </div>
  )
}
