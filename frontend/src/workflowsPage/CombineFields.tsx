/**
 * The fields of a Combine step in the editor's panel: the Join it merges after, chosen among the
 * Joins that come before it on every path, and whether and how an Agent may resolve its Conflicts.
 */
import { useId } from 'react'
import { joinChoices, setJoin } from '../workflows/combineStep'
import { readStepTree } from '../workflows/stepTree'
import { ErrorAt, FieldProblem } from './Fields'
import { ResolveFields } from './ResolveFields'
import type { Props } from './StepFields'
import { useControl } from './useFieldEdits'

export function CombineFields(props: Props<'combine'>) {
  return (
    <>
      <JoinPicker {...props} />
      <ResolveFields
        source={props.source}
        path={props.step.path}
        note="Without it a Conflict fails the step. With it a Gate follows whatever the Agent resolved, for your go or no, before any later Step."
      />
    </>
  )
}

function JoinPicker({ source, step }: Props<'combine'>) {
  const id = useId()
  const { edits, disabled, problem } = useControl(source, [...step.path, 'join'])
  const tree = readStepTree(source.text).tree
  const choices = tree ? joinChoices(tree, step.path) : []
  const named = step.join ?? ''
  // A Join the file names that does not come before it is still shown, so that it can be seen.
  const listed = named && !choices.includes(named) ? [...choices, named] : choices
  return (
    <div className="run-stack">
      <label htmlFor={id}>Join</label>
      {listed.length === 0 ? (
        <span className="muted">No Join before this step.</span>
      ) : (
        <select
          id={id}
          value={named}
          disabled={disabled}
          onChange={(e) => edits.make(setJoin(step.path, e.target.value))}
        >
          {named === '' && <option value="">Choose a Join</option>}
          {listed.map((join) => (
            <option key={join} value={join}>
              {choices.includes(join) ? join : `${join} (not before this step)`}
            </option>
          ))}
        </select>
      )}
      <ErrorAt source={source} path={[...step.path, 'join']} />
      <FieldProblem reason={problem} />
    </div>
  )
}
