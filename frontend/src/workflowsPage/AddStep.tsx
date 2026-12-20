import { useState } from 'react'
import { useWorkflowSchema } from '../workflows/fileApi'
import { kindChoices } from '../workflows/kindChoices'
import type { AddableKind } from '../workflows/stepOps'
import { FieldProblem } from './Fields'

const ADDABLE: AddableKind[] = ['agent', 'model', 'condition', 'issue', 'task', 'notify', 'gate', 'delegate', 'join', 'combine', 'merge']

/** A button that asks which kind of Step to add, there where it stands. */
export function AddStep({
  label,
  disabled,
  onAdd,
}: {
  label: string
  disabled: boolean
  /** Add a Step of the kind, or give why not. */
  onAdd: (kind: AddableKind) => string | null
}) {
  const [choosing, setChoosing] = useState(false)
  const [reason, setReason] = useState<string | null>(null)
  const schema = useWorkflowSchema()
  const groups = schema.data ? kindChoices(schema.data, ADDABLE) : []
  return (
    <div className="step-add">
      <button
        type="button"
        aria-expanded={choosing}
        disabled={disabled}
        onClick={() => {
          setReason(null)
          setChoosing(!choosing)
        }}
      >
        {label}
      </button>
      {choosing && schema.isError && <FieldProblem reason="The kinds of Step could not be read." />}
      {choosing && schema.isPending && <small className="muted">Reading the kinds of Step…</small>}
      {choosing && groups.length > 0 && (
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
        </div>
      )}
      <FieldProblem reason={reason} />
    </div>
  )
}
