import { stepCard } from '../workflows/stepCard'
import type { TreeStep } from '../workflows/stepTree'

/**
 * One Step of the tree: its id, its kind and the essentials. With `onOpen` the card is a button
 * that opens the Step to be edited.
 */
export function StepCard({
  step,
  open,
  onOpen,
}: {
  step: TreeStep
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
    </>
  )
  if (!onOpen) return <div className="step-card">{content}</div>
  return (
    <button type="button" className="step-card" aria-expanded={open} onClick={onOpen}>
      {content}
    </button>
  )
}
