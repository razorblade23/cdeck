import { stepCard, type Sentences } from '../workflows/stepCard'
import { ProblemText } from '../workflows/ProblemText'
import type { TreeStep } from '../workflows/stepTree'

/**
 * One Step of the tree: its id, its kind, the essentials, the rest of its fields under More, and the error if it is about it. With
 * `onOpen` the card is a button that opens the Step to be edited.
 */
export function StepCard({
  step,
  error,
  sentences,
  open,
  onOpen,
}: {
  step: TreeStep
  error: string | null
  /** What the latest check said of each Step, by id. */
  sentences?: Sentences
  open?: boolean
  onOpen?: () => void
}) {
  const card = stepCard(step, sentences)
  const content = (
    <>
      <span className="step-card-head">
        <strong className="step-card-id">{step.id}</strong>
        <small className="step-card-kind">{card.kind}</small>
      </span>
      {card.sentence !== card.kind && <span className="step-sentence">{card.sentence}</span>}
      {card.facts.map((fact) => (
        <small key={fact.label} className="step-fact">
          <span className="muted">{fact.label}:</span> {fact.value}
        </small>
      ))}
      {error != null && (
        <span className="workflow-problem">
          <ProblemText message={error} plain />
        </span>
      )}
    </>
  )
  const invalid = error !== null || undefined
  // More sits beside the card, not in it: a button holds no other control. It stays as you left
  // it because the card is kept by the Step's id while the text changes.
  const more = card.more.length > 0 && (
    <details className="step-more">
      <summary>More</summary>
      {card.more.map((field) => (
        <small key={field.label} className="step-fact">
          <span className="muted">{field.label}:</span> {field.value}
        </small>
      ))}
    </details>
  )
  if (!onOpen) {
    return (
      <>
        <div className="step-card" data-invalid={invalid}>
          {content}
        </div>
        {more}
      </>
    )
  }
  return (
    <>
      <button
        type="button"
        className="step-card"
        data-invalid={invalid}
        aria-expanded={open}
        onClick={onOpen}
      >
        {content}
      </button>
      {more}
    </>
  )
}
