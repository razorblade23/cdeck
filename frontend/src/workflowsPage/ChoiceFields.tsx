/** The editor's checkboxes, which write back into the file's text as its other fields do. */
import { Fragment } from 'react'
import { errorAt } from '../workflows/errorPlace'
import { chooseItem } from '../workflows/fieldEdits'
import { flagEdit } from '../workflows/settings'
import type { Edit, Path } from '../workflows/yamlEdit'
import { ErrorAt, FieldError, FieldProblem, type Source } from './Fields'
import { useControl } from './useFieldEdits'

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
  const { edits, disabled, problem } = useControl(source, path)
  return (
    <div className="run-stack">
      <label className="side-panel-check">
        <input
          type="checkbox"
          checked={checked}
          disabled={disabled}
          onChange={(e) => edits.make(flagEdit(path, e.target.checked, standard))}
        />
        {label}
      </label>
      <ErrorAt source={source} path={path} />
      <FieldProblem reason={problem} />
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
  /** The edits that tick or untick an option, where its place in the list is not all. */
  edit?: (option: string, ticked: boolean) => Edit[]
  /** What an option is called, where that is not the word the file writes. */
  name?: (option: string) => string
  /** What is said beside an option. */
  note?: (option: string) => string | null
  /** What is said where there is nothing to list. */
  empty?: string
}

/** A list of the file whose items are chosen among those there are. */
export function ChoicesField(props: ChoicesProps) {
  const { source, path, label, options, chosen, edit, note, empty, name } = props
  const { edits, disabled, problem } = useControl(source, path)
  const listed = [...new Set([...options, ...chosen])]
  const found = errorAt(source.error, path)
  // The item the error is about, said under its box; any other is said below them all.
  const invalid = typeof found?.item === 'number' ? chosen[found.item] : undefined
  return (
    <fieldset className="side-panel-list">
      <legend>{label}</legend>
      {listed.length === 0 && empty && <span className="muted">{empty}</span>}
      {listed.map((option) => (
        <Fragment key={option}>
          <label className="side-panel-check">
            <input
              type="checkbox"
              checked={chosen.includes(option)}
              disabled={disabled}
              onChange={(e) =>
                edits.make(
                  ...(edit?.(option, e.target.checked) ??
                    chooseItem(path, chosen, option, e.target.checked)),
                )
              }
            />
            {name ? name(option) : option}
            {note && <FieldProblem reason={note(option)} />}
          </label>
          {option === invalid && <FieldError source={source} />}
        </Fragment>
      ))}
      {found && invalid === undefined && <FieldError source={source} />}
      <FieldProblem reason={problem} />
    </fieldset>
  )
}
