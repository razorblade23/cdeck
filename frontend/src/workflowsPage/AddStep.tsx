import { useState } from 'react'
import { useWorkflowPatterns, useWorkflowSchema } from '../workflows/fileApi'
import { kindChoices } from '../workflows/kindChoices'
import type { AddableKind, PatternShape } from '../workflows/stepOps'
import { Icon } from '../icons'
import { FieldProblem } from './Fields'

const ADDABLE: AddableKind[] = ['agent', 'model', 'condition', 'issue', 'task', 'notify', 'gate', 'delegate', 'join', 'combine', 'merge']

/** A button that asks which kind of Step to add, there where it stands. */
export function AddStep({
  label,
  quiet = false,
  disabled,
  onAdd,
  onAddPattern,
}: {
  label: string
  /** Stands back, as a quiet button, where it ends a Condition's branch. */
  quiet?: boolean
  disabled: boolean
  /** Add a Step of the kind, or give why not. */
  onAdd: (kind: AddableKind) => string | null
  /** Add the Steps of a Pattern, or give why not. */
  onAddPattern: (pattern: PatternShape) => string | null
}) {
  const [choosing, setChoosing] = useState(false)
  const [reason, setReason] = useState<string | null>(null)
  const schema = useWorkflowSchema()
  const patterns = useWorkflowPatterns().data ?? []
  const groups = schema.data ? kindChoices(schema.data, ADDABLE) : []
  return (
    <div className="step-add">
      <button
        type="button"
        className={quiet ? 'quiet-button' : undefined}
        aria-expanded={choosing}
        disabled={disabled}
        onClick={() => {
          setReason(null)
          setChoosing(!choosing)
        }}
      >
        {quiet && <Icon name="plus" />}
        {label}
      </button>
      {choosing && schema.isError && <FieldProblem reason="The kinds of Step could not be read." />}
      {choosing && schema.isPending && <small className="muted">Reading the kinds of Step…</small>}
      {choosing && (groups.length > 0 || patterns.length > 0) && (
        <div className="kind-choices" role="group" aria-label="Kind of Step to add">
          {groups.map((group) => (
            <section key={group.group} aria-label={group.group}>
              <h4>{group.group}</h4>
              {group.kinds.map((choice) => (
                <button
                  key={choice.kind}
                  type="button"
                  className="kind-choice"
                  disabled={disabled}
                  onClick={() => {
                    setChoosing(false)
                    setReason(onAdd(choice.kind))
                  }}
                >
                  <strong>{choice.label}</strong>
                  <span>{choice.description}</span>
                  <span className="muted">{choice.useWhen}</span>
                </button>
              ))}
            </section>
          ))}
          {patterns.length > 0 && (
            <section aria-label="Patterns">
              <h4>Patterns</h4>
              {patterns.map((pattern) => (
                <button
                  key={pattern.id}
                  type="button"
                  className="kind-choice"
                  disabled={disabled}
                  onClick={() => {
                    setChoosing(false)
                    setReason(onAddPattern(pattern))
                  }}
                >
                  <strong>{pattern.name}</strong>
                  <span>{pattern.sentence}</span>
                </button>
              ))}
            </section>
          )}
        </div>
      )}
      <FieldProblem reason={reason} />
    </div>
  )
}
