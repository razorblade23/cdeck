import { Icon } from '../icons'
import { stepCard, type MoreField, type Reads, type Sentences } from '../workflows/stepCard'
import { ProblemText } from '../workflows/ProblemText'
import type { TreeStep } from '../workflows/stepTree'
import { CONNECTION_LABELS, type Connection } from '../workflows/connections'

/**
 * One Step of the tree: its id, its kind, the essentials, the rest of its fields under More, and the error if it is about it. With
 * `onOpen` the card is a button that opens the Step to be edited.
 */
export function StepCard({
  step,
  error,
  sentences,
  reads,
  open,
  onOpen,
  onOpenRead,
  canOpenRead,
  connections,
}: {
  step: TreeStep
  error: string | null
  /** What the latest check said of each Step, by id. */
  sentences?: Sentences
  /** The Steps each Step reads, by id, from the latest check. */
  reads?: Reads
  open?: boolean
  onOpen?: () => void
  /** Open the Step a Reads line names, where it can be found. */
  onOpenRead?: (id: string) => void
  canOpenRead?: (id: string) => boolean
  /** How this card relates to the open Step, if it does. */
  connections?: Connection[]
}) {
  const card = stepCard(step, sentences, reads)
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
      {[card.when, card.guard].map(
        (line) =>
          line && (
            <small key={line} className="step-guard">
              {line.split('`').map((part, index) =>
                index % 2 === 1 ? <code key={index}>{part}</code> : part,
              )}
            </small>
          ),
      )}
      {error != null && (
        <span className="workflow-problem">
          <ProblemText message={error} plain />
        </span>
      )}
    </>
  )
  // A name in the Reads line opens its Step, so it cannot sit inside the card's own button.
  const readsLine = card.reads.length > 0 && (
    <small className="step-reads">
      <span className="muted">Reads:</span>{' '}
      {card.reads.map((id, index) => (
        <span key={id}>
          {index > 0 && ', '}
          {onOpenRead && canOpenRead?.(id) ? (
            <button type="button" className="step-reads-link" onClick={() => onOpenRead(id)}>
              {id}
            </button>
          ) : (
            id
          )}
        </span>
      ))}
    </small>
  )
  const marks = connections?.length ? (
    <span className="step-connections">
      {connections.map((connection) => (
        <small key={connection} className="step-connection" data-connection={connection}>
          <span aria-hidden="true">{connection === 'feeds' ? '\u2192' : '\u2190'}</span>{' '}
          {CONNECTION_LABELS[connection]}
        </small>
      ))}
    </span>
  ) : null
  const tied = connections?.length ? connections.join(' ') : undefined
  const invalid = error !== null || undefined
  // More sits in the card beside its button, not inside it. It stays as you left it because the card is kept by the Step's id while the text changes.
  const more = card.more.length > 0 && (
    <details className="step-more">
      <summary>
        More
        <span className="step-more-count">
          <span aria-hidden="true">· </span>
          {card.more.length}
        </span>
        <Icon name="chevronDown" className="fold-chevron" />
      </summary>
      <dl className="step-more-fields">
        {card.more.map((field) => (
          <div key={field.label} className="step-more-field">
            <dt>{field.label}</dt>
            <dd>
              <MoreValue field={field} />
            </dd>
          </div>
        ))}
      </dl>
    </details>
  )
  if (!onOpen) {
    return (
      <div className="step-card" data-invalid={invalid} data-connected={tied}>
        {marks}
        {content}
        {readsLine}
        {more}
      </div>
    )
  }
  return (
    <div
      className="step-card"
      data-openable
      data-open={open || undefined}
      data-invalid={invalid}
      data-connected={tied}
    >
      {marks}
      <button type="button" className="step-card-main" aria-expanded={open} onClick={onOpen}>
        {content}
      </button>
      {readsLine}
      {more}
    </div>
  )
}

/** A folded field's value by its shape: a list as one token an item, a flat mapping as pairs. */
function MoreValue({ field }: { field: MoreField }) {
  const { items, pairs } = field
  if ((items ?? pairs)?.length === 0) return <span className="muted">none</span>
  if (items) {
    return (
      <ul className="step-more-items">
        {items.map((item, index) => (
          <li key={index}>{item}</li>
        ))}
      </ul>
    )
  }
  if (pairs) {
    return (
      <span className="step-more-pairs">
        {pairs.map((pair, index) => (
          <span key={pair.key}>
            {index > 0 && <span className="muted"> · </span>}
            <span className="muted">{pair.key}</span> {pair.value}
          </span>
        ))}
      </span>
    )
  }
  return field.nested ? <code className="step-more-code">{field.value}</code> : <>{field.value}</>
}
