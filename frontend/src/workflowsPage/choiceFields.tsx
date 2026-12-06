/** The editor's checkboxes, which write back into the file's text as its other fields do. */
import { Fragment } from 'react'
import { errorAt } from '../workflows/errorPlace'
import { choiceEdit, flagEdit } from '../workflows/settings'
import { type Path, whyNotEditable } from '../workflows/yamlEdit'
import { ErrorAt, FieldError, FieldProblem, type Source } from './fields'
import { useFieldEdits } from './useFieldEdits'

type FlagProps = {
  source: Source
  path: Path
  label: string
  checked: boolean
  /** What the file means where it doesn't say. */
  standard: boolean
}

/** A true or false of the file. */
export function FlagField({ source, path, label, checked, standard }: FlagProps) {
  const edits = useFieldEdits(source)
  const blocked = whyNotEditable(source.text, path)
  return (
    <div className="run-stack">
      <label className="side-panel-check">
        <input
          type="checkbox"
          checked={checked}
          disabled={source.readOnly || blocked !== null}
          onChange={(e) => edits.make(flagEdit(path, e.target.checked, standard))}
        />
        {label}
      </label>
      <ErrorAt source={source} path={path} />
      <FieldProblem reason={blocked ?? edits.reason} />
    </div>
  )
}

type ChoicesProps = {
  source: Source
  path: Path
  label: string
  /** What can be chosen; what the file names besides is listed after them. */
  options: string[]
  /** What the file's list holds. */
  chosen: string[]
  /** Whether the list is left out of the file when it has no items. */
  optional?: boolean
}

/** A list of the file whose items are chosen among those there are. */
export function ChoicesField({ source, path, label, options, chosen, optional }: ChoicesProps) {
  const edits = useFieldEdits(source)
  const blocked = whyNotEditable(source.text, path)
  const found = errorAt(source.error, path)
  // The item the error is about, said under its box; any other is said below them all.
  const invalid = typeof found?.item === 'number' ? chosen[found.item] : undefined
  return (
    <fieldset className="side-panel-list">
      <legend>{label}</legend>
      {[...new Set([...options, ...chosen])].map((option) => (
        <Fragment key={option}>
          <label className="side-panel-check">
            <input
              type="checkbox"
              checked={chosen.includes(option)}
              disabled={source.readOnly || blocked !== null}
              onChange={(e) =>
                edits.make(choiceEdit(path, chosen, option, e.target.checked, optional))
              }
            />
            {option}
          </label>
          {option === invalid && <FieldError source={source} />}
        </Fragment>
      ))}
      {found && invalid === undefined && <FieldError source={source} />}
      <FieldProblem reason={blocked ?? edits.reason} />
    </fieldset>
  )
}
