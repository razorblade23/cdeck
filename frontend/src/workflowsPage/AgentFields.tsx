/**
 * The fields of an Agent step in the editor's panel.
 */
import { Fragment, useId, useState } from 'react'
import {
  addOutputField,
  type AgentStep,
  chooseGrant,
  chooseValue,
  type FieldType,
  type Limit,
  LIMITS,
  type OutputField,
  readAgent,
  removeOutputField,
  removeValue,
  renameOutputField,
  setChangesFiles,
  setFieldType,
  setLimit,
  setQuestions,
  setRequired,
  typedNumber,
  type ValueList,
  valuesPath,
} from '../workflows/agentStep'
import { errorAt } from '../workflows/errorPlace'
import { type Path, whyNotEditable } from '../workflows/yamlEdit'
import { FieldError, FieldProblem, ListField, type Source, TextField } from './fields'
import type { Props } from './stepFields'
import { useFieldEdits } from './useFieldEdits'

const TYPE_NAMES: Record<FieldType, string> = {
  string: 'Text',
  choice: 'Choice',
  number: 'Number',
  integer: 'Whole number',
  boolean: 'True or false',
  array: 'List',
  object: 'Object',
}

const LIMIT_NAMES: Record<Limit, string> = {
  minutes: 'Minutes',
  usd: 'Cost in USD',
  turns: 'Turns',
}

type Part = { source: Source; path: Path; agent: AgentStep }

export function AgentFields({ source, step }: Props<'agent'>) {
  const { path } = step
  const agent = readAgent(source.text, path)
  const part = { source, path, agent }
  return (
    <>
      <TextField
        source={source}
        path={[...path, 'skill']}
        label="Skill"
        value={agent.skill}
        optional
      />
      <TextField
        source={source}
        path={[...path, 'prompt']}
        label="Prompt"
        value={agent.prompt}
        optional
        multiline
      />
      <ChangesFiles {...part} />
      <Grants {...part} />
      <Output {...part} />
      <fieldset className="side-panel-list">
        <legend>Limits</legend>
        {LIMITS.map((limit) => (
          <LimitField key={limit} {...part} limit={limit} />
        ))}
        <ErrorHere source={source} path={[...path, 'limits']} />
      </fieldset>
      <TextField
        source={source}
        path={[...path, 'model']}
        label="Model"
        value={agent.model}
        optional
      />
      <FailsOn {...part} />
      <Ask {...part} />
    </>
  )
}

/** The file's error, where the field at `path` is the one to show it. */
function ErrorHere({ source, path }: { source: Source; path: Path }) {
  return errorAt(source.error, path) && <FieldError source={source} />
}

/** A field's edits, and whether what is at `path` can be changed here. */
function useControl(source: Source, path: Path) {
  const edits = useFieldEdits(source)
  const blocked = whyNotEditable(source.text, path)
  return {
    edits,
    disabled: source.readOnly || blocked !== null,
    problem: blocked ?? edits.reason,
  }
}

function ChangesFiles({ source, path, agent }: Part) {
  const { edits, disabled, problem } = useControl(source, [...path, 'changes_files'])
  return (
    <div className="run-stack">
      <label className="side-panel-check">
        <input
          type="checkbox"
          checked={agent.changesFiles}
          disabled={disabled}
          // As typing, so that ticking it back leaves the file as it was.
          onChange={(e) => edits.type(setChangesFiles(path, e.target.checked))}
          onBlur={edits.done}
        />
        Changes files
      </label>
      <ErrorHere source={source} path={[...path, 'changes_files']} />
      <FieldProblem reason={problem} />
    </div>
  )
}

function Grants({ source, path, agent }: Part) {
  const { edits, disabled, problem } = useControl(source, [...path, 'grants'])
  const names = [...new Set([...agent.definedGrants, ...agent.grants])]
  const found = errorAt(source.error, [...path, 'grants'])
  const invalid = typeof found?.item === 'number' ? agent.grants[found.item] : undefined
  return (
    <fieldset className="side-panel-list">
      <legend>Grants</legend>
      {names.length === 0 && <span className="muted">The file defines none.</span>}
      {names.map((name) => (
        <Fragment key={name}>
          <label className="side-panel-check">
            <input
              type="checkbox"
              checked={agent.grants.includes(name)}
              disabled={disabled}
              onChange={(e) =>
                edits.make(...chooseGrant(source.text, path, name, e.target.checked))
              }
            />
            {name}
            {!agent.definedGrants.includes(name) && (
              <small className="warning">not defined in the file</small>
            )}
          </label>
          {name === invalid && <FieldError source={source} />}
        </Fragment>
      ))}
      {found && invalid === undefined && <FieldError source={source} />}
      <FieldProblem reason={problem} />
    </fieldset>
  )
}

function Output({ source, path, agent }: Part) {
  const edits = useFieldEdits(source)
  return (
    <fieldset className="side-panel-list">
      <legend>Output fields</legend>
      {agent.output.map((field, index) => (
        // By place, so that renaming a field keeps what you are about to press.
        <OutputFieldRow key={index} source={source} path={path} field={field} number={index + 1} />
      ))}
      <button
        type="button"
        disabled={source.readOnly}
        onClick={() => edits.make(...addOutputField(source.text, path))}
      >
        Add field
      </button>
      <ErrorHere source={source} path={[...path, 'output']} />
      <FieldProblem reason={edits.reason} />
    </fieldset>
  )
}

function OutputFieldRow({
  source,
  path,
  field,
  number,
}: {
  source: Source
  path: Path
  field: OutputField
  number: number
}) {
  const at = [...path, 'output', 'properties', field.name]
  const { edits, disabled, problem } = useControl(source, at)
  // The name is written when you leave it: half typed, it could be another field's.
  const [name, setName] = useState<string | null>(null)
  const rename = () => {
    if (name === null) return
    edits.make(...renameOutputField(source.text, path, field.name, name))
    setName(null)
  }
  const label = `Field ${number}`
  return (
    <div className="run-stack side-panel-group">
      <input
        type="text"
        aria-label={`${label} name`}
        autoCapitalize="off"
        autoComplete="off"
        value={name ?? field.name}
        readOnly={disabled}
        onChange={(e) => setName(e.target.value)}
        onBlur={rename}
        onKeyDown={(e) => {
          if (e.key === 'Enter') rename()
        }}
      />
      <select
        aria-label={`${label} type`}
        value={field.type ?? ''}
        disabled={disabled}
        onChange={(e) =>
          edits.make(
            ...setFieldType(source.text, path, field.name, e.target.value as FieldType),
          )
        }
      >
        {field.type === null && (
          <option value="" disabled>
            Other
          </option>
        )}
        {Object.entries(TYPE_NAMES).map(([type, called]) => (
          <option key={type} value={type}>
            {called}
          </option>
        ))}
      </select>
      <label className="side-panel-check">
        <input
          type="checkbox"
          checked={field.required}
          disabled={disabled}
          onChange={(e) =>
            edits.make(...setRequired(source.text, path, field.name, e.target.checked))
          }
        />
        Required
      </label>
      {field.type === 'choice' && (
        <ListField
          source={source}
          path={[...at, 'enum']}
          label="Choices"
          item="Choice"
          values={field.values}
        />
      )}
      <button
        type="button"
        aria-label={`Remove ${label.toLowerCase()}`}
        disabled={disabled}
        onClick={() => edits.make(...removeOutputField(source.text, path, field.name))}
      >
        Remove field
      </button>
      <ErrorHere source={source} path={at} />
      <FieldProblem reason={problem} />
    </div>
  )
}

function LimitField({ source, path, agent, limit }: Part & { limit: Limit }) {
  const id = useId()
  const { edits, disabled, problem } = useControl(source, [...path, 'limits', limit])
  // What you type stays as typed, such as `2.` on the way to `2.5`.
  const [typing, setTyping] = useState<string | null>(null)
  const refused = typing !== null && typedNumber(typing) === undefined
  return (
    <div className="run-stack">
      <label htmlFor={id}>{LIMIT_NAMES[limit]}</label>
      <input
        id={id}
        type="text"
        inputMode={limit === 'turns' ? 'numeric' : 'decimal'}
        value={typing ?? agent.limits[limit] ?? ''}
        readOnly={disabled}
        onChange={(e) => {
          setTyping(e.target.value)
          const value = typedNumber(e.target.value)
          if (value !== undefined) edits.type(setLimit(source.text, path, limit, value))
        }}
        onBlur={() => {
          setTyping(null)
          edits.done()
        }}
      />
      <ErrorHere source={source} path={[...path, 'limits', limit]} />
      <FieldProblem reason={refused ? 'Not a number, so the file is not changed.' : problem} />
    </div>
  )
}

/** The values a field can have, where its schema says. */
const offered = (field: OutputField | undefined): string[] | null => {
  if (field?.type === 'boolean') return ['true', 'false']
  return field && (field.type === 'choice' || field.values.length > 0)
    ? field.values.filter((value) => value !== '')
    : null
}

/** The output fields, and any other that the list names. */
const fieldNames = (fields: OutputField[], named: Record<string, string[]>) => [
  ...new Set([...fields.map((field) => field.name), ...Object.keys(named)]),
]

function FailsOn({ source, path, agent }: Part) {
  const names = fieldNames(agent.output, agent.failsOn)
  return (
    <fieldset className="side-panel-list">
      <legend>Fails on</legend>
      {names.length === 0 && <span className="muted">Needs an output field.</span>}
      {names.map((name) => {
        const values = offered(agent.output.find((field) => field.name === name))
        const chosen = agent.failsOn[name] ?? []
        // A field with no values to offer takes the ones you write.
        return values === null && agent.output.some((field) => field.name === name) ? (
          <ListField
            key={name}
            source={source}
            path={valuesPath(path, 'failsOn', name)}
            label={name}
            item={`Value of ${name}`}
            values={chosen}
            remove={(index) => removeValue(source.text, path, 'failsOn', name, index)}
          />
        ) : (
          <Values
            key={name}
            source={source}
            path={path}
            list="failsOn"
            field={name}
            values={values ?? []}
            chosen={chosen}
          />
        )
      })}
      <ErrorHere source={source} path={[...path, 'fails_on']} />
    </fieldset>
  )
}

/** The values of one output field, each ticked where the list has it. */
function Values({
  source,
  path,
  list,
  field,
  values,
  chosen,
}: {
  source: Source
  path: Path
  list: ValueList
  field: string
  values: string[]
  chosen: string[]
}) {
  const { edits, disabled, problem } = useControl(source, valuesPath(path, list, field))
  return (
    <fieldset className="side-panel-list">
      <legend>{field}</legend>
      {[...new Set([...values, ...chosen])].map((value) => (
        <label key={value} className="side-panel-check">
          <input
            type="checkbox"
            checked={chosen.includes(value)}
            disabled={disabled}
            onChange={(e) =>
              edits.make(
                ...chooseValue(source.text, path, list, field, value, e.target.checked),
              )
            }
          />
          {value}
        </label>
      ))}
      <ErrorHere source={source} path={valuesPath(path, list, field)} />
      <FieldProblem reason={problem} />
    </fieldset>
  )
}

function Ask({ source, path, agent }: Part) {
  const id = useId()
  const { edits, disabled, problem } = useControl(source, [...path, 'ask', 'questions'])
  const required = agent.output.filter((field) => field.required)
  const texts = required.filter((field) => field.type === 'string').map((field) => field.name)
  const questions = [...new Set([...texts, ...(agent.questions ? [agent.questions] : [])])]
  const choices = required.filter((field) => field.type === 'choice' || field.values.length > 0)
  const when = fieldNames(choices, agent.askWhen)
  return (
    <fieldset className="side-panel-list">
      <legend>Ask</legend>
      <small className="muted">
        When the Agent has questions for you. It takes a required choice field that says so and a
        required text field that holds the questions.
      </small>
      <label htmlFor={id}>Questions field</label>
      <select
        id={id}
        value={agent.questions ?? ''}
        disabled={disabled}
        onChange={(e) => edits.make(...setQuestions(source.text, path, e.target.value))}
      >
        <option value="">None</option>
        {questions.map((name) => (
          <option key={name} value={name}>
            {name}
          </option>
        ))}
      </select>
      <ErrorHere source={source} path={[...path, 'ask', 'questions']} />
      <FieldProblem reason={problem} />
      {when.length > 0 && <span>Asking when</span>}
      {when.map((name) => (
        <Values
          key={name}
          source={source}
          path={path}
          list="askWhen"
          field={name}
          values={offered(agent.output.find((field) => field.name === name)) ?? []}
          chosen={agent.askWhen[name] ?? []}
        />
      ))}
      <ErrorHere source={source} path={[...path, 'ask']} />
    </fieldset>
  )
}
