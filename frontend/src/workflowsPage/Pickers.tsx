/**
 * Pickers for a field that names something else: an earlier Step, or one of a list of names. What
 * the file names that is not offered is still shown, so that it can be seen.
 */
import { useId } from 'react'
import { type DelegateField, offered, setDelegateField, stepsBefore } from '../workflows/delegateStep'
import { readStepTree, type StepKind, type TreeStep } from '../workflows/stepTree'
import type { Edit, Path } from '../workflows/yamlEdit'
import { ErrorAt, FieldProblem, type Source } from './Fields'
import { useControl } from './useFieldEdits'

type PickerProps = {
  source: Source
  path: Path
  label: string
  value: string | null
  choices: string[]
  /** What is said where there is nothing to choose. */
  none: string
  /** Whether the choices are still being read. */
  wait?: boolean
  /** The edit that names `chosen`; by default it sets the text at `path`. */
  write?: (chosen: string) => Edit
}

/** A choice among `choices` for the text at `path`. */
export function ChoicePicker({ source, path, label, value, choices, none, wait, write }: PickerProps) {
  const id = useId()
  const { edits, disabled, problem } = useControl(source, path)
  const named = value ?? ''
  const shown = offered(choices, named)
  return (
    <div className="run-stack">
      <label htmlFor={id}>{label}</label>
      {shown.length === 0 ? (
        <span className="muted">{wait ? 'Reading the choices…' : none}</span>
      ) : (
        <select
          id={id}
          value={named}
          disabled={disabled}
          onChange={(e) => edits.make(write?.(e.target.value) ?? { op: 'set', path, value: e.target.value })}
        >
          {named === '' && <option value="">Choose one</option>}
          {shown.map(({ value: choice, listed }) => (
            <option key={choice} value={choice}>
              {listed ? choice : `${choice} (not offered)`}
            </option>
          ))}
        </select>
      )}
      <ErrorAt source={source} path={path} />
      <FieldProblem reason={problem} />
    </div>
  )
}

/** A choice among the steps of `kind` before `step`, for its field `field`. */
export function StepPicker(props: {
  source: Source
  step: TreeStep
  field: DelegateField
  label: string
  value: string | null
  kind: StepKind
  none: string
}) {
  const { source, step, field, label, value, kind, none } = props
  const tree = readStepTree(source.text).tree
  const choices = tree ? stepsBefore(tree, step.path, kind) : []
  const path = [...step.path, field]
  // Typed through the same edit the pure module gives, so that one place writes the field.
  return (
    <ChoicePicker
      source={source}
      path={path}
      label={label}
      value={value}
      choices={choices}
      none={none}
      write={(chosen) => setDelegateField(step.path, field, chosen)}
    />
  )
}
