import { useState } from 'react'
import { KIND_LABELS } from '../workflows/stepCard'
import type { StepKind } from '../workflows/stepTree'
import { FieldProblem } from './Fields'

/** A button that asks which kind of Step to add, there where it stands. */
export function AddStep({
  label,
  disabled,
  onAdd,
}: {
  label: string
  disabled: boolean
  /** Add a Step of the kind, or give why not. */
  onAdd: (kind: StepKind) => string | null
}) {
  const [choosing, setChoosing] = useState(false)
  const [reason, setReason] = useState<string | null>(null)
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
      {choosing && (
        <div className="run-row" role="group" aria-label="Kind of Step to add">
          {(Object.keys(KIND_LABELS) as StepKind[]).map((kind) => (
            <button
              key={kind}
              type="button"
              disabled={disabled}
              onClick={() => {
                setChoosing(false)
                setReason(onAdd(kind))
              }}
            >
              {KIND_LABELS[kind]}
            </button>
          ))}
        </div>
      )}
      <FieldProblem reason={reason} />
    </div>
  )
}
