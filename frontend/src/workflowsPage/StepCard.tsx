import { stepCard } from '../workflows/stepCard'
import type { TreeStep } from '../workflows/stepTree'

/**
 * One Step of the tree: its id, its kind, the essentials and the error if it is about it. With
 * `onOpen` the card is a button that opens the Step to be edited.
 */
export function StepCard({
  step,
  error,
  open,
  onOpen,
}: {
  step: TreeStep
  error: string | null
  open?: boolean
  onOpen?: () => void
}) {
  const card = stepCard(step)
  const content = (
    <>
      <span className="run-row">
        <strong>{step.id}</strong>
        <small className="muted">{card.kind}</small>
      </span>
      {card.facts.map((fact) => (
        <small key={fact.label} className="step-fact">
          <span className="muted">{fact.label}:</span> {fact.value}
        </small>
      ))}
      {error != null && <span className="workflow-problem">{error}</span>}
    </>
  )
  const invalid = error !== null || undefined
  if (!onOpen) {
    return (
      <div className="step-card" data-invalid={invalid}>
        {content}
      </div>
    )
  }
  return (
    <button
      type="button"
      className="step-card"
      data-invalid={invalid}
      aria-expanded={open}
      onClick={onOpen}
    >
      {content}
    </button>
  )
}
