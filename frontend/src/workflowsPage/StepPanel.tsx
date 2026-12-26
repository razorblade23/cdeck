import { type ComponentType, useId, useMemo } from 'react'
import { stepDocsUrl } from '../docsSite'
import { Icon } from '../icons'
import { ProblemText } from '../workflows/ProblemText'
import { panelSlot } from '../workflows/errorPlace'
import { useWorkflowSchema } from '../workflows/fileApi'
import { namingFields, renameStepId } from '../workflows/stepRename'
import { stepCard } from '../workflows/stepCard'
import type { StepReads } from '../workflows/stepMove'
import type { TreeStep } from '../workflows/stepTree'
import { FieldProblem, type Source } from './Fields'
import { GuardFields } from './GuardFields'
import { SidePanel } from './SidePanel'
import { type Reshape, StepActions } from './StepActions'
import { STEP_EDITORS } from './stepEditors'
import { useNameField } from './useFieldEdits'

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
      <a className="step-docs" href={stepDocsUrl(step.kind)} target="_blank" rel="noreferrer">
        <Icon name="book" />
        Documentation
      </a>
      {/* By where the Step stands, not its id, so that the field keeps the focus as it is renamed. */}
      <StepId key={JSON.stringify(step.path)} source={source} id={step.id} />
      {/* Fields of its own for each Step, so that none carries over what another was told. */}
      <div key={JSON.stringify([step.path, step.id])} className="run-stack">
        {source.error && !panelSlot(source.error) && (
          <small className="workflow-problem">
            <ProblemText message={source.error.message} />
          </small>
        )}
        <Fields source={source} step={step} />
        <GuardFields source={source} step={step} />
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

/** A Step's id, written as you type it, with every reference to it following. */
function StepId({ source, id }: { source: Source; id: string }) {
  const inputId = useId()
  const schema = useWorkflowSchema()
  const naming = useMemo(() => (schema.data ? namingFields(schema.data) : null), [schema.data])
  const field = useNameField(source, id, (text, from, to) =>
    naming
      ? renameStepId(text, from, to, naming)
      : "The Workflow schema isn't read yet, so the id can't be changed.",
  )
  return (
    <div className="run-stack">
      <label htmlFor={inputId}>Id</label>
      <input
        id={inputId}
        type="text"
        autoCapitalize="off"
        autoComplete="off"
        autoCorrect="off"
        value={field.value}
        readOnly={source.readOnly}
        onChange={(e) => field.type(e.target.value)}
        onBlur={field.done}
      />
      <small className="muted">Fields that name this Step follow the new id.</small>
      <FieldProblem reason={field.reason} />
    </div>
  )
}
