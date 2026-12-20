import type { ComponentType } from 'react'
import { ProblemText } from '../workflows/ProblemText'
import { panelSlot } from '../workflows/errorPlace'
import { stepCard } from '../workflows/stepCard'
import type { StepReads } from '../workflows/stepMove'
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
  usedBy,
  reading,
  onOpenStep,
  onClose,
}: {
  step: TreeStep
  source: Source
  last: boolean
  reshape: Reshape
  /** The Steps that read this one, from the latest check. */
  usedBy: TreeStep[]
  /** Which Steps read which, from the latest check, for the warnings of Move to… */
  reading: StepReads
  onOpenStep: (step: TreeStep) => void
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
        <section className="step-used-by" aria-label="Used by">
          <strong>Used by</strong>
          {usedBy.length === 0 ? (
            <small className="muted">No other Step reads this one.</small>
          ) : (
            <ul className="step-used-by-list">
              {usedBy.map((reader) => (
                <li key={reader.id}>
                  <button type="button" onClick={() => onOpenStep(reader)}>
                    {reader.id}
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
      {/* By the Step's id, so that its buttons keep the focus as it moves. */}
      <StepActions key={step.id} step={step} source={source} last={last} reshape={reshape} reading={reading} />
    </SidePanel>
  )
}
