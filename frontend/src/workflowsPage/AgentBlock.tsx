/**
 * The settings of an Agent that a step may run, as a switch and, while it is on, the Grants, Limits,
 * Agent and Model: a Combine step's `resolve:` and a Merge step's `resolve:` and `fix_checks:` are
 * all this.
 */
import { type ReactNode, useId } from 'react'
import { FILE_AGENTS, type Resolve } from '../workflows/combineStep'
import type { Edit } from '../workflows/yamlEdit'
import type { Path } from '../workflows/stepTree'
import { Grants, Limits } from './AgentFields'
import { ErrorAt, FieldProblem, type Source, TextField } from './Fields'
import { useControl } from './useFieldEdits'

type Props = {
  source: Source
  /** Where the block stands. */
  at: Path
  /** The block, or null where the step has none. */
  block: Resolve | null
  legend: string
  /** What the switch says. */
  label: string
  note: string
  setOn: (on: boolean) => Edit
  setAgent: (agent: string) => Edit
  /** More settings, shown first while the block is on. */
  children?: ReactNode
  /** More settings, shown last while the block is on. */
  after?: ReactNode
}

export function AgentBlock({ source, at, block, legend, label, note, setOn, setAgent, children, after }: Props) {
  const { edits, disabled, problem } = useControl(source, at)
  return (
    <fieldset className="side-panel-list">
      <legend>{legend}</legend>
      <label className="side-panel-check">
        <input
          type="checkbox"
          role="switch"
          className="switch"
          checked={block !== null}
          disabled={disabled}
          onChange={(e) => edits.make(setOn(e.target.checked))}
        />
        {label}
      </label>
      <small className="muted">{note}</small>
      <ErrorAt source={source} path={at} />
      <FieldProblem reason={problem} />
      {block && (
        <>
          {children}
          <Grants source={source} path={at} agent={block} />
          <Limits
            source={source}
            path={at}
            limits={block.limits}
            note={`For each Attempt. Where none is set: ${block.defaultLimits}.`}
          />
          <AgentPicker source={source} at={at} block={block} setAgent={setAgent} />
          <TextField
            source={source}
            path={[...at, 'model']}
            label="Model"
            value={block.model}
            optional
          />
          {after}
        </>
      )}
    </fieldset>
  )
}

function AgentPicker({
  source,
  at,
  block,
  setAgent,
}: {
  source: Source
  at: Path
  block: Resolve
  setAgent: (agent: string) => Edit
}) {
  const id = useId()
  const agentAt = [...at, 'agent']
  const { edits, disabled, problem } = useControl(source, agentAt)
  const named = block.agent ?? ''
  return (
    <div className="run-stack">
      <label htmlFor={id}>Agent</label>
      <select
        id={id}
        value={named}
        disabled={disabled}
        onChange={(e) => edits.make(setAgent(e.target.value))}
      >
        <option value="">The file’s ({block.fileAgent})</option>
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
      <ErrorAt source={source} path={agentAt} />
      <FieldProblem reason={problem} />
    </div>
  )
}
