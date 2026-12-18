/**
 * The fields of a Combine step in the editor's panel: the Join it merges after, chosen among the
 * Joins that come before it on every path, and whether and how an Agent may resolve its Conflicts.
 */
import { useId } from 'react'
import {
  FILE_AGENTS,
  joinChoices,
  readResolve,
  type Resolve,
  resolvePath,
  setJoin,
  setResolve,
  setResolveAgent,
} from '../workflows/combineStep'
import { type Path, readStepTree } from '../workflows/stepTree'
import { Grants, Limits } from './AgentFields'
import { ErrorAt, FieldProblem, type Source, TextField } from './Fields'
import type { Props } from './StepFields'
import { useControl } from './useFieldEdits'

export function CombineFields(props: Props<'combine'>) {
  return (
    <>
      <JoinPicker {...props} />
      <ResolveFields source={props.source} path={props.step.path} />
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

/** The switch that writes `resolve:` or takes it out, and while it is there its four settings. */
function ResolveFields({ source, path }: { source: Source; path: Path }) {
  const at = resolvePath(path)
  const { edits, disabled, problem } = useControl(source, at)
  const resolve = readResolve(source.text, path)
  return (
    <fieldset className="side-panel-list">
      <legend>Conflicts</legend>
      <label className="side-panel-check">
        <input
          type="checkbox"
          role="switch"
          className="switch"
          checked={resolve !== null}
          disabled={disabled}
          onChange={(e) => edits.make(setResolve(path, e.target.checked))}
        />
        Let an Agent resolve Conflicts
      </label>
      <small className="muted">
        Without it a Conflict fails the step. With it a Gate follows whatever the Agent resolved,
        for your go or no, before any later Step.
      </small>
      <ErrorAt source={source} path={at} />
      <FieldProblem reason={problem} />
      {resolve && (
        <>
          <Grants source={source} path={at} agent={resolve} />
          <Limits
            source={source}
            path={at}
            limits={resolve.limits}
            note={`For each Attempt. Where none is set: ${resolve.defaultLimits}.`}
          />
          <AgentPicker source={source} path={path} resolve={resolve} />
          <TextField
            source={source}
            path={[...at, 'model']}
            label="Model"
            value={resolve.model}
            optional
          />
        </>
      )}
    </fieldset>
  )
}

function AgentPicker({ source, path, resolve }: { source: Source; path: Path; resolve: Resolve }) {
  const id = useId()
  const at = [...resolvePath(path), 'agent']
  const { edits, disabled, problem } = useControl(source, at)
  const named = resolve.agent ?? ''
  return (
    <div className="run-stack">
      <label htmlFor={id}>Agent</label>
      <select
        id={id}
        value={named}
        disabled={disabled}
        onChange={(e) => edits.make(setResolveAgent(path, e.target.value))}
      >
        <option value="">The file’s ({resolve.fileAgent})</option>
        {Object.entries(FILE_AGENTS).map(([key, name]) => (
          <option key={key} value={key}>
            {name}
          </option>
        ))}
        {/* One the file names that there isn't is still shown, so that it can be seen. */}
        {named !== '' && !Object.keys(FILE_AGENTS).includes(named) && (
          <option value={named}>{named}</option>
        )}
      </select>
      <ErrorAt source={source} path={at} />
      <FieldProblem reason={problem} />
    </div>
  )
}
