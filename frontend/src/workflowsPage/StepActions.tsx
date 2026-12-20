import { useState } from 'react'
import { addStep, insertPattern, deleteStep, deletionWarning, moveStep, type Reshaped } from '../workflows/stepOps'
import type { TreeStep } from '../workflows/stepTree'
import type { StepReads } from '../workflows/stepMove'
import { AddStep } from './AddStep'
import { FieldProblem, type Source } from './Fields'
import { MoveTo } from './MoveTo'

/** Make a change to the shape of the Workflow, or give why it isn't made. */
export type Reshape = (shaped: Reshaped) => string | null

/** What can be done to the open Step's place in the Workflow. */
export function StepActions({
  step,
  source,
  last,
  reshape,
  reading,
}: {
  step: TreeStep
  source: Source
  /** Whether no Step follows it in its list. */
  last: boolean
  reshape: Reshape
  /** What the latest check says of which Steps read which. */
  reading: StepReads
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
      <MoveTo
        step={step}
        text={source.text}
        reading={reading}
        disabled={source.readOnly}
        reshape={reshape}
      />
      <AddStep
        label="Add Step above"
        disabled={source.readOnly}
        onAdd={(kind) => reshape(addStep(source.text, step.path.slice(0, -1), index, kind))}
        onAddPattern={(pattern) =>
          reshape(insertPattern(source.text, step.path.slice(0, -1), index, pattern))
        }
      />
      <FieldProblem reason={reason} />
    </div>
  )
}
