import type { ComponentType } from 'react'
import { panelSlot } from '../workflows/errorPlace'
import { stepCard } from '../workflows/stepCard'
import type { TreeStep } from '../workflows/stepTree'
import type { Source } from './fields'
import { SidePanel } from './SidePanel'
import { STEP_EDITORS } from './stepEditors'

/** One Step of the tree, opened to be edited. */
export function StepPanel({
  step,
  source,
  onClose,
}: {
  step: TreeStep
  source: Source
  onClose: () => void
}) {
  const Fields = STEP_EDITORS[step.kind] as
    | ComponentType<{ source: Source; step: TreeStep }>
    | undefined
  if (!Fields) return null
  return (
    <SidePanel title={`${stepCard(step).kind} ${step.id}`} onClose={onClose}>
      {/* Fields of its own for each Step, so that none carries over what another was told. */}
      <div key={JSON.stringify(step.path)} className="run-stack">
        {source.error && !panelSlot(source.error) && (
          <small className="workflow-problem">{source.error.message}</small>
        )}
        <Fields source={source} step={step} />
      </div>
    </SidePanel>
  )
}
