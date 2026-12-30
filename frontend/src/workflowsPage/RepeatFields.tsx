/**
 * The fields of a Repeat step in the editor's panel (ADR-0063): how many Passes at most, and the
 * value that ends it, chosen from what the Steps of its body give. The body itself is edited in
 * the tree, below the card.
 */
import { Fragment, useId } from 'react'
import { clauseParts } from '../workflows/branchHeading'
import { errorAt } from '../workflows/errorPlace'
import {
  MAX_PASSES,
  setMax,
  setUntilField,
  untilFields,
  untilInPath,
} from '../workflows/repeatEdits'
import { ChoicesField } from './ChoiceFields'
import { ErrorAt, FieldProblem } from './Fields'
import type { Props } from './StepFields'
import { useControl } from './useFieldEdits'

export function RepeatFields({ source, step }: Props<'repeat'>) {
  const maxId = useId()
  const untilId = useId()
  const maxPath = [...step.path, 'max']
  const valuePath = [...step.path, 'until', 'value']
  const max = useControl(source, maxPath)
  const until = useControl(source, valuePath)
  const fields = untilFields(source.text, step)
  const named = step.until.value ?? ''
  const field = fields.find((one) => one.name === named)
  const written = step.max ?? ''
  const list = step.untilList
  const checkOnly = step.lastPass === 'check_only'

  return (
    <>
      <div className="run-stack">
        <label htmlFor={maxId}>Passes at most</label>
        <select
          id={maxId}
          value={written}
          aria-invalid={errorAt(source.error, maxPath) !== null || undefined}
          disabled={max.disabled}
          onChange={(e) => max.edits.make(setMax(step.path, Number(e.target.value)))}
        >
          {!MAX_PASSES.some((n) => String(n) === written) && (
            <option value={written}>{written || 'Choose a number'}</option>
          )}
          {MAX_PASSES.map((n) => (
            <option key={n} value={n}>
              {n}
            </option>
          ))}
        </select>
        <small className="muted">
          {checkOnly ? (
            <>
              The last Pass ends at the check: where it doesn&apos;t match, the rest is Skipped and
              the Run goes on. Change <code>last_pass</code> in the YAML view.
            </>
          ) : (
            `If the Passes run out before the ${list ? 'values below match' : 'value below matches'}, the Repeat fails.`
          )}
        </small>
        <ErrorAt source={source} path={maxPath} />
        <FieldProblem reason={max.problem} />
      </div>
      {list ? (
        <div className="run-stack">
          <span>Ends when all of these match</span>
          {list.map((clause, index) => (
            <span key={index}>
              {clauseParts(clause).map((part, i) =>
                part.code ? <code key={i}>{part.text}</code> : <Fragment key={i}>{part.text}</Fragment>,
              )}
            </span>
          ))}
          <small className="muted">
            Checked once the last of these Steps has succeeded or is Skipped. Change the list in the
            YAML view.
          </small>
          <ErrorAt source={source} path={[...step.path, 'until']} />
        </div>
      ) : (
        <>
        <div className="run-stack">
          <label htmlFor={untilId}>Ends when</label>
          <select
            id={untilId}
            value={named}
            aria-invalid={errorAt(source.error, valuePath) !== null || undefined}
            disabled={until.disabled}
            onChange={(e) => {
              const next = fields.find((one) => one.name === e.target.value)
              if (next) until.edits.make(setUntilField(step.path, next))
            }}
          >
            {!field && <option value={named}>{named ? `${named} (not offered)` : 'Choose a value'}</option>}
            {fields.map((one) => (
              <option key={one.name} value={one.name}>
                {one.name}
              </option>
            ))}
          </select>
          <small className="muted">
            Checked right after that Step succeeds or is Skipped: a match ends the Repeat at once and
            Skips the rest of the Pass.
          </small>
          <ErrorAt source={source} path={valuePath} />
          <FieldProblem reason={until.problem} />
          {fields.length === 0 && (
            <small className="muted">
              No Step in the body gives a value to end on: add an Agent or Model step whose output has a
              field with a fixed set of values, or a Gate.
            </small>
          )}
        </div>
        <ChoicesField
          source={source}
          path={untilInPath(step.path)}
          label={`${named || 'The value'} is`}
          options={field?.values ?? []}
          chosen={step.until.in}
          empty="Choose a value to end on above."
        />
        </>
      )}
    </>
  )
}
