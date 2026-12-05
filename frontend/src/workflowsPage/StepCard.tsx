import { stepCard } from '../workflows/stepCard'
import type { TreeStep } from '../workflows/stepTree'

/** One Step of the tree: its id, its kind and the essentials. */
export function StepCard({ step }: { step: TreeStep }) {
  const card = stepCard(step)
  return (
    <div className="step-card">
      <div className="run-row">
        <strong>{step.id}</strong>
        <small className="muted">{card.kind}</small>
      </div>
      {card.facts.map((fact) => (
        <small key={fact.label} className="step-fact">
          <span className="muted">{fact.label}:</span> {fact.value}
        </small>
      ))}
    </div>
  )
}
