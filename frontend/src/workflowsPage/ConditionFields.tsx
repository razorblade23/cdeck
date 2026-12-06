/**
 * The fields of a Condition step in the editor's panel: the value it reads and its cases, each
 * chosen from what the file's Steps give, so that none is misspelled.
 */
import { Fragment, useId } from 'react'
import {
  addCase,
  caseRemovalWarning,
  conditionView,
  removeCase,
  renameCase,
  setValue,
} from '../workflows/conditionEdits'
import { errorAt } from '../workflows/errorPlace'
import type { Branch } from '../workflows/stepTree'
import { ErrorAt, FieldError, FieldProblem } from './Fields'
import type { Props } from './StepFields'
import { useControl } from './useFieldEdits'

export function ConditionFields({ source, step }: Props<'condition'>) {
  const id = useId()
  const valuePath = [...step.path, 'value']
  const { edits, blocked, disabled } = useControl(source, valuePath)
  const { values, choices, unused } = conditionView(source.text, step)
  const read = step.value ?? ''
  const cases = step.branches.filter((branch) => !branch.otherwise)
  // The case the error is about, by its place; one about them all is said below them.
  const found = errorAt(source.error, [...step.path, 'cases'])
  const invalid = typeof found?.item === 'number' ? cases[found.item] : undefined

  const remove = (branch: Branch) => {
    const warning = caseRemovalWarning(branch)
    if (warning && !window.confirm(warning)) return
    edits.make(removeCase(branch))
  }

  return (
    <>
      <div className="run-stack">
        <label htmlFor={id}>Reads</label>
        <select
          id={id}
          value={read}
          aria-invalid={errorAt(source.error, valuePath) !== null || undefined}
          disabled={disabled}
          onChange={(e) => edits.make(setValue(step.path, e.target.value))}
        >
          {!read && <option value="">Choose a value</option>}
          {read && !values.includes(read) && (
            <option value={read}>{read} (can't be read here)</option>
          )}
          {values.map((value) => (
            <option key={value} value={value}>
              {value}
            </option>
          ))}
        </select>
        <ErrorAt source={source} path={valuePath} />
        <FieldProblem reason={blocked} />
        {values.length === 0 && (
          <small className="muted">
            No Step before this one gives a value a Condition can read: a required choice of an Agent
            step's output, or a Gate's answer.
          </small>
        )}
      </div>
      <fieldset className="side-panel-list">
        <legend>Cases</legend>
        {cases.map((branch) => (
          <Fragment key={branch.name}>
            <div className="side-panel-item">
              <select
                aria-label={`Value of case ${branch.name}`}
                aria-invalid={branch === invalid || undefined}
                value={branch.name}
                disabled={source.readOnly}
                onChange={(e) => edits.make(renameCase(branch, e.target.value))}
              >
                <option value={branch.name}>
                  {branch.name}
                  {choices && !choices.includes(branch.name) && ' (not one of the values)'}
                </option>
                {unused.map((choice) => (
                  <option key={choice} value={choice}>
                    {choice}
                  </option>
                ))}
              </select>
              <button
                type="button"
                aria-label={`Remove case ${branch.name}`}
                disabled={source.readOnly}
                onClick={() => remove(branch)}
              >
                ✕
              </button>
            </div>
            {branch === invalid && <FieldError source={source} />}
          </Fragment>
        ))}
        {unused.map((choice) => (
          <button
            key={choice}
            type="button"
            disabled={source.readOnly}
            onClick={() => edits.make(addCase(step.path, choice))}
          >
            Add case {choice}
          </button>
        ))}
        {choices === null && <small className="muted">Choose a value above to add cases.</small>}
        {found && !invalid && <FieldError source={source} />}
        <FieldProblem reason={edits.reason} />
      </fieldset>
    </>
  )
}
