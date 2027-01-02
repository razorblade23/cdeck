/**
 * The fields of a Model step in the editor's panel: those of an Agent step that a Model step
 * has, and the Backend it runs on.
 */
import { useId } from 'react'
import { readAgent, setLimit, typedNumber } from '../workflows/agentStep'
import { backendChoices, readBackend, setBackend } from '../workflows/modelStep'
import { useBackends } from '../settings/api'
import { Ask, FailsOn, Output, AssessFields } from './AgentFields'
import { ErrorAt, FieldProblem, NumberField, TextField } from './Fields'
import { KeepModelField } from './KeepModelField'
import { NotesField } from './NotesSettings'
import type { Props } from './StepFields'
import { useControl } from './useFieldEdits'

export function ModelFields({ source, step }: Props<'model'>) {
  const { path } = step
  const model = readAgent(source.text, path)
  const part = { source, path, agent: model }
  return (
    <>
      <TextField
        source={source}
        path={[...path, 'prompt']}
        label="Prompt"
        value={model.prompt}
        optional
        multiline
      />
      <NotesField source={source} path={path} />
      <BackendPicker {...part} />
      <TextField
        source={source}
        path={[...path, 'model']}
        label="Model"
        value={model.model}
        optional
      />
      <KeepModelField source={source} path={path} />
      <Output {...part} />
      <fieldset className="side-panel-list">
        <legend>Limits</legend>
        <NumberField
          source={source}
          path={[...path, 'limits', 'minutes']}
          label="Minutes"
          value={model.limits.minutes}
          inputMode="decimal"
          edit={(typed) => {
            const value = typedNumber(typed)
            return value === undefined ? null : setLimit(source.text, path, 'minutes', value)
          }}
          refusal="Not a number, so the file is not changed."
        />
        <ErrorAt source={source} path={[...path, 'limits']} />
      </fieldset>
      <FailsOn {...part} />
      <Ask {...part} />
      <AssessFields {...part} onBackend={readBackend(source.text, path) !== null} />
    </>
  )
}

function BackendPicker({ source, path }: Pick<Parameters<typeof Output>[0], 'source' | 'path'>) {
  const id = useId()
  const backends = useBackends()
  const { edits, disabled, problem } = useControl(source, [...path, 'backend'])
  const named = readBackend(source.text, path)
  const choices = backendChoices(
    (backends.data?.backends ?? []).map((backend) => backend.name),
    named,
  )
  return (
    <div className="run-stack">
      <label htmlFor={id}>Backend</label>
      <select
        id={id}
        value={named ?? ''}
        disabled={disabled}
        onChange={(e) => edits.make(setBackend(path, e.target.value))}
      >
        {choices.map((choice) => (
          <option key={choice.value} value={choice.value}>
            {choice.label}
          </option>
        ))}
      </select>
      <ErrorAt source={source} path={[...path, 'backend']} />
      <FieldProblem reason={problem} />
    </div>
  )
}
