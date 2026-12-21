/**
 * A Step's Guard in the editor's panel (ADR-0063): the field it tests, the values that let the
 * Run carry on, and the message sent when they don't. Offered only in a version 2 file.
 */
import { useId } from 'react'
import {
  addGuard,
  chooseGuardValue,
  guardFields,
  guardOffered,
  guardWhenPath,
  isGuarded,
  readGuard,
  removeGuard,
  setGuardField,
} from '../workflows/guardEdits'
import type { TreeStep } from '../workflows/stepTree'
import { ChoicesField } from './ChoiceFields'
import { ErrorAt, FieldProblem, type Source, TextField } from './Fields'
import { useControl } from './useFieldEdits'

export function GuardFields({ source, step }: { source: Source; step: TreeStep }) {
  const id = useId()
  const guardPath = [...step.path, 'guard']
  const { edits, disabled, problem } = useControl(source, guardPath)
  if (!isGuarded(step)) return null
  const guard = readGuard(step)
  const fields = guardFields(source.text, step)
  const offered = guardOffered(source.text)
  if (!guard && !offered) return null
  const field = fields.find((one) => one.name === guard?.field)

  return (
    <fieldset className="side-panel-list">
      <legend>Guard</legend>
      <small className="muted">
        The Run carries on only when the Step&apos;s result is one of these values. Otherwise it
        ends Completed, sends the message and Skips the rest.
      </small>
      {!offered && (
        <small className="warning">
          A Guard needs version 2. Change the file&apos;s version in the Workflow settings, or
          remove this Guard.
        </small>
      )}
      {guard ? (
        <>
          {fields.length > 1 && (
            <>
              <label htmlFor={id}>Field</label>
              <select
                id={id}
                value={guard.field}
                disabled={disabled}
                onChange={(e) => {
                  const next = fields.find((one) => one.name === e.target.value)
                  if (next) edits.make(setGuardField(step, next, guard.otherwise))
                }}
              >
                {!field && <option value={guard.field}>{guard.field} (not offered)</option>}
                {fields.map((one) => (
                  <option key={one.name} value={one.name}>
                    {one.name}
                  </option>
                ))}
              </select>
            </>
          )}
          <ChoicesField
            source={source}
            path={guardWhenPath(step, guard.field)}
            label={`Carries on when ${guard.field} is`}
            options={field?.values ?? []}
            chosen={guard.values}
            edit={(option, ticked) =>
              chooseGuardValue(guardWhenPath(step, guard.field), guard.values, option, ticked, field)
            }
            empty="Nothing to choose from."
          />
          <TextField
            source={source}
            path={[...guardPath, 'otherwise']}
            label="Message when it isn't"
            value={guard.otherwise}
            multiline
          />
          <button type="button" disabled={disabled} onClick={() => edits.make(removeGuard(step))}>
            Remove Guard
          </button>
        </>
      ) : fields.length > 0 ? (
        <button
          type="button"
          disabled={disabled}
          onClick={() => edits.make(addGuard(step, fields[0]))}
        >
          Add Guard
        </button>
      ) : (
        <small className="muted">
          {step.kind === 'condition'
            ? 'Choose a value this Condition reads, with choices, to guard.'
            : 'No choice field in its output to test. Add one to the output first.'}
        </small>
      )}
      <ErrorAt source={source} path={guardPath} />
      <FieldProblem reason={problem} />
    </fieldset>
  )
}
