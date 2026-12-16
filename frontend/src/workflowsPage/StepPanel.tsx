import type { ComponentType } from 'react'
import { ProblemText } from '../workflows/ProblemText'
import { panelSlot } from '../workflows/errorPlace'
import { stepCard } from '../workflows/stepCard'
import type { TreeStep } from '../workflows/stepTree'
import type { Source } from './Fields'
import { SidePanel } from './SidePanel'
import { type Reshape, StepActions } from './StepActions'
import { STEP_EDITORS } from './stepEditors'

/** One Step of the tree, opened to be edited. */
export function StepPanel({
  step,
  source,
  last,
  reshape,
  onClose,
}: {
  step: TreeStep
  source: Source
  last: boolean
  reshape: Reshape
  onClose: () => void
}) {
  const Fields = STEP_EDITORS[step.kind] as ComponentType<{ source: Source; step: TreeStep }>
  return (
    <SidePanel title={`${stepCard(step).kind} ${step.id}`} onClose={onClose}>
      {/* Fields of its own for each Step, so that none carries over what another was told. */}
      <div key={JSON.stringify([step.path, step.id])} className="run-stack">
        {source.error && !panelSlot(source.error) && (
          <small className="workflow-problem">
            <ProblemText message={source.error.message} />
          </small>
        )}
        <Fields source={source} step={step} />
      </div>
      {/* By the Step's id, so that its buttons keep the focus as it moves. */}
      <StepActions key={step.id} step={step} source={source} last={last} reshape={reshape} />
    </SidePanel>
  )
}
