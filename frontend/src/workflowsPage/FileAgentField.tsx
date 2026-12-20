/** The Agent that runs each Agent step that names none: the file's `agent:`. */
import { useId } from 'react'
import { FILE_AGENTS } from '../workflows/combineStep'
import { setFileAgent } from '../workflows/settings'
import { ErrorAt, FieldProblem, type Source } from './Fields'
import { useControl } from './useFieldEdits'

export function FileAgentField({ source, value }: { source: Source; value: string | null }) {
  const id = useId()
  const path = ['agent']
  const { edits, disabled, problem } = useControl(source, path)
  const named = value ?? ''
  return (
    <div className="run-stack">
      <label htmlFor={id}>Agent</label>
      <select
        id={id}
        value={named}
        disabled={disabled}
        onChange={(e) => edits.make(setFileAgent(e.target.value))}
      >
        <option value="">Not set (Claude Code)</option>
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
      <small className="muted">For each Agent step that names no Agent of its own.</small>
      <ErrorAt source={source} path={path} />
      <FieldProblem reason={problem} />
    </div>
  )
}
