import { stepCard } from '../workflows/stepCard'
import type { TreeStep } from '../workflows/stepTree'

/** One Step of the tree: its id, its kind, the essentials and the error if it is about it. */
export function StepCard({ step, error }: { step: TreeStep; error: string | null }) {
  const card = stepCard(step)
  return (
    <div className="step-card" data-invalid={error !== null || undefined}>
      <div className="run-row">
        <strong>{step.id}</strong>
        <small className="muted">{card.kind}</small>
      </div>
      {card.facts.map((fact) => (
        <small key={fact.label} className="step-fact">
          <span className="muted">{fact.label}:</span> {fact.value}
        </small>
      ))}
      {error !== null && <small className="workflow-problem">{error}</small>}
    </div>
  )
}
