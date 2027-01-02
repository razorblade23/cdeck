/**
 * The fields of an Agent step in the editor's panel.
 */
import { useId } from 'react'
import {
  addOutputField,
  addAssess,
  assessChoices,
  type AgentLimit,
  type AgentStep,
  chooseGrant,
  chooseMcpServer,
  chooseValue,
  type FieldType,
  LIMITS,
  nameOutputField,
  type OutputField,
  readAgent,
  requiredChoices,
  removeOutputField,
  removeAssess,
  removeValue,
  setChangesFiles,
  setFieldType,
  setLimit,
  setPullRequestBody,
  setQuestions,
  setRequired,
  setAssessField,
  THINKING_LEVELS,
  typedNumber,
  ASSESS_FIELDS,
  type AssessField,
  SUGGEST_FIELDS,
  type SuggestField,
  setSuggestField,
  type ValueList,
  valuesPath,
} from '../workflows/agentStep'
import { setText } from '../workflows/fieldEdits'
import {
  addVerifyCommand,
  MOST_COMMANDS,
  readVerify,
  readVerifySettings,
  removeVerifyCommand,
  setVerifyDir,
  setVerifySetting,
  setVerifyRun,
} from '../workflows/verifyStep'
import type { Path } from '../workflows/yamlEdit'
import { ChoicesField } from './ChoiceFields'
import { ErrorAt, FieldProblem, ListField, NumberField, type Source, TextField } from './Fields'
import { KeepModelField } from './KeepModelField'
import { NotesField } from './NotesSettings'
import type { Props } from './StepFields'
import { useControl, useFieldEdits, useNameField } from './useFieldEdits'

const TYPE_NAMES: Record<FieldType, string> = {
  string: 'Text',
  choice: 'Choice',
  number: 'Number',
  integer: 'Whole number',
  boolean: 'True or false',
  array: 'List',
  object: 'Object',
}

const LIMIT_NAMES: Record<AgentLimit, string> = {
  minutes: 'Minutes',
  usd: 'Cost in USD',
  turns: 'Turns',
  tokens: 'Tokens',
}

export type Part = { source: Source; path: Path; agent: AgentStep }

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
      <NotesField source={source} path={path} />
      <Grants {...part} />
      <McpServers {...part} />
      <Output {...part} />
      <Limits
        source={source}
        path={path}
        limits={LIMITS.map((limit) => ({ limit, value: agent.limits[limit] }))}
      />
      <TextField
        source={source}
        path={[...path, 'model']}
        label="Model"
        value={agent.model}
        optional
      />
      <KeepModelField source={source} path={path} />
      <Thinking {...part} />
      <FailsOn {...part} />
      <Ask {...part} />
      <AssessFields {...part} />
      <PullRequest {...part} />
      <VerifyCommands {...part} />
    </>
  )
}

function Thinking({ source, path, agent }: Part) {
  const id = useId()
  const at = [...path, 'thinking']
  const { edits, disabled, problem } = useControl(source, at)
  const written = agent.thinking ?? ''
  return (
    <div className="run-stack">
      <label htmlFor={id}>Thinking level</label>
      <select
        id={id}
        value={written}
        disabled={disabled}
        onChange={(e) => edits.make(setText(at, e.target.value, true))}
      >
        <option value="">The Agent’s default</option>
        {/* A word the file has that is no level stays shown, so that the select doesn't hide it. */}
        {written !== '' && !THINKING_LEVELS.includes(written) && (
          <option value={written}>{written}</option>
        )}
        {THINKING_LEVELS.map((level) => (
          <option key={level} value={level}>
            {level}
          </option>
        ))}
      </select>
      <ErrorAt source={source} path={at} />
      <FieldProblem reason={problem} />
    </div>
  )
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
      <ErrorAt source={source} path={[...path, 'changes_files']} />
      <FieldProblem reason={problem} />
    </div>
  )
}

type LimitsProps = {
  source: Source
  path: Path
  limits: { limit: AgentLimit; value: string | null }[]
  /** What is said of them all. */
  note?: string
}

/** The `limits` of what is at `path`, an Agent step or a Combine step's `resolve`. */
export function Limits({ source, path, limits, note }: LimitsProps) {
  return (
    <fieldset className="side-panel-list">
      <legend>Limits</legend>
      {note && <small className="muted">{note}</small>}
      {limits.map(({ limit, value }) => (
        <NumberField
          key={limit}
          source={source}
          path={[...path, 'limits', limit]}
          label={LIMIT_NAMES[limit]}
          value={value}
          inputMode={limit === 'turns' || limit === 'tokens' ? 'numeric' : 'decimal'}
          edit={(typed) => {
            const number = typedNumber(typed)
            return number === undefined ? null : setLimit(source.text, path, limit, number)
          }}
          refusal="Not a number, so the file is not changed."
        />
      ))}
      <ErrorAt source={source} path={[...path, 'limits']} />
    </fieldset>
  )
}

type GrantsProps = {
  source: Source
  path: Path
  agent: Pick<AgentStep, 'grants' | 'definedGrants'>
}

/** The `grants` of what is at `path`, an Agent step or a Combine step's `resolve`. */
export function Grants({ source, path, agent }: GrantsProps) {
  return (
    <ChoicesField
      source={source}
      path={[...path, 'grants']}
      label="Grants"
      options={agent.definedGrants}
      chosen={agent.grants}
      edit={(name, ticked) => chooseGrant(source.text, path, name, ticked)}
      note={(name) => (agent.definedGrants.includes(name) ? null : 'not defined in the file')}
      empty="The file defines none."
    />
  )
}

/** The file's MCP servers the Step takes. They are defined in the workflow settings. */
function McpServers({ source, path, agent }: Part) {
  return (
    <ChoicesField
      source={source}
      path={[...path, 'mcp_servers']}
      label="MCP servers"
      options={agent.definedMcpServers}
      chosen={agent.mcpServers}
      edit={(name, ticked) => chooseMcpServer(source.text, path, name, ticked)}
      note={(name) => (agent.definedMcpServers.includes(name) ? null : 'not defined in the file')}
      empty="The file defines none. Define them in the workflow settings."
    />
  )
}

export function Output({ source, path, agent }: Part) {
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
      <ErrorAt source={source} path={[...path, 'output']} />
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
  const name = useNameField(source, field.name, (before, from, to) =>
    nameOutputField(before, path, from, to),
  )
  const label = `Field ${number}`
  return (
    <div className="run-stack side-panel-group">
      <input
        type="text"
        aria-label={`${label} name`}
        autoCapitalize="off"
        autoComplete="off"
        value={name.value}
        readOnly={disabled}
        onChange={(e) => name.type(e.target.value)}
        onBlur={name.done}
      />
      <FieldProblem reason={name.reason} />
      <select
        aria-label={`${label} type`}
        value={field.type ?? ''}
        disabled={disabled}
        onChange={(e) =>
          edits.make(...setFieldType(source.text, path, field.name, e.target.value as FieldType))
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
      <ErrorAt source={source} path={at} />
      <FieldProblem reason={problem} />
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

export function FailsOn({ source, path, agent }: Part) {
  return (
    <fieldset className="side-panel-list">
      <legend>Fails on</legend>
      <WhenValues source={source} path={path} agent={agent} list="failsOn" />
      <ErrorAt source={source} path={[...path, 'fails_on']} />
    </fieldset>
  )
}

/** For each output field, the values of it that are in the list, to tick or to write. */
function WhenValues({ source, path, agent, list }: Part & { list: 'failsOn' | 'assessWhen' }) {
  const named = list === 'failsOn' ? agent.failsOn : (agent.assess?.when ?? {})
  // Assess takes only required choice fields; any other the file names stays, to be removed.
  const names =
    list === 'assessWhen'
      ? fieldNames(requiredChoices(agent.output), named)
      : fieldNames(agent.output, named)
  return (
    <>
      {names.length === 0 && <span className="muted">Needs an output field.</span>}
      {names.map((name) => {
        const values = offered(agent.output.find((field) => field.name === name))
        const chosen = named[name] ?? []
        // A field with no values to offer takes the ones you write.
        return list === 'failsOn' && values === null && agent.output.some((field) => field.name === name) ? (
          <ListField
            key={name}
            source={source}
            path={valuesPath(path, list, name)}
            label={name}
            item={`Value of ${name}`}
            values={chosen}
            remove={(index) => removeValue(source.text, path, list, name, index)}
          />
        ) : (
          <Values
            key={name}
            source={source}
            path={path}
            list={list}
            field={name}
            values={values ?? []}
            chosen={chosen}
          />
        )
      })}
    </>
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
              edits.make(...chooseValue(source.text, path, list, field, value, e.target.checked))
            }
          />
          {value}
        </label>
      ))}
      <ErrorAt source={source} path={valuesPath(path, list, field)} />
      <FieldProblem reason={problem} />
    </fieldset>
  )
}

export function Ask({ source, path, agent }: Part) {
  const id = useId()
  const { edits, disabled, problem } = useControl(source, [...path, 'ask', 'questions'])
  const required = agent.output.filter((field) => field.required)
  const texts = required.filter((field) => field.type === 'string').map((field) => field.name)
  const questions = [...new Set([...texts, ...(agent.questions ? [agent.questions] : [])])]
  const choices = requiredChoices(agent.output)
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
      <ErrorAt source={source} path={[...path, 'ask', 'questions']} />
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
      <ErrorAt source={source} path={[...path, 'ask']} />
    </fieldset>
  )
}

/** The Step's `pull_request:`, for an Agent step only: it writes the Pull request's description. */
function PullRequest({ source, path, agent }: Part) {
  const id = useId()
  const { edits, disabled, problem } = useControl(source, [...path, 'pull_request', 'body'])
  const chosen = agent.pullRequestBody
  const texts = agent.output.filter((field) => field.type === 'string').map((field) => field.name)
  // A Step that changes files is always refused: it is offered none, and may only take out its own.
  const names = [...new Set([...(agent.changesFiles ? [] : texts), ...(chosen ? [chosen] : [])])]
  const offered = !agent.changesFiles || chosen !== null
  return (
    <fieldset className="side-panel-list">
      <legend>Pull request</legend>
      <small className="muted">
        The Step writes the Pull request's description, taken from a text field of its output. Only
        a Step that doesn't change files can.
      </small>
      {offered && (
        <>
          <label htmlFor={id}>Description field</label>
          <select
            id={id}
            value={chosen ?? ''}
            disabled={disabled}
            onChange={(e) => edits.make(...setPullRequestBody(source.text, path, e.target.value))}
          >
            <option value="">None</option>
            {names.map((name) => (
              <option key={name} value={name}>
                {name}
              </option>
            ))}
          </select>
        </>
      )}
      <ErrorAt source={source} path={[...path, 'pull_request', 'body']} />
      <FieldProblem reason={problem} />
      <ErrorAt source={source} path={[...path, 'pull_request']} />
    </fieldset>
  )
}

const ASSESS_NAMES: Record<AssessField, string> = {
  kind: 'Kind field',
  effort: 'Effort field',
  areas: 'Areas field',
  reason: 'Reason field',
  note: 'Note field',
  overlaps: 'Overlaps field',
}

const SUGGEST_NAMES: Record<SuggestField, string> = {
  value: 'Suggestion field',
  reason: 'Suggestion reason field',
  related: 'Related Tasks field',
}

type AssessProps = Part & {
  /** A Model step with a `backend`, which may have no Note and no suggestion. */
  onBackend?: boolean
}

/** The Step's `assess:`: what it says of the Task's Assessment, in terms of its output fields. */
export function AssessFields({ source, path, agent, onBackend = false }: AssessProps) {
  const edits = useFieldEdits(source)
  const { assess } = agent
  return (
    <fieldset className="side-panel-list">
      <legend>Assessment</legend>
      {assess === null ? (
        <button
          type="button"
          disabled={source.readOnly}
          onClick={() => edits.make(...addAssess(path))}
        >
          Add assessment
        </button>
      ) : (
        <>
          <small className="muted">
            Sets the Task's Kind, Effort and Areas from the output. The kind is a text field, which
            cdeck gives every Kind, or a choice field of Kinds; the effort a choice field of
            trivial, small and large; the areas a list of text, which cdeck gives every Area of the
            Project. It takes a required text field for the reason and, optionally, a required
            list of whole numbers for the Tasks it overlaps. It can also name a text field that is left on
            the Task as a Note of the Category triage; a Model step with a Backend can't. Nor can
            it name the three fields of a suggestion: a required choice field whose duplicate,
            already_done, not_worth_doing or blocked holds the Run at a Gate, a text field for why,
            and a list of whole numbers for the related Tasks.
          </small>
          <span>Assess when</span>
          <WhenValues source={source} path={path} agent={agent} list="assessWhen" />
          {ASSESS_FIELDS.map((key) => (
            <AssessPicker
              key={key}
              source={source}
              path={path}
              agent={agent}
              field={key}
              label={ASSESS_NAMES[key]}
              refused={onBackend && key === 'note'}
            />
          ))}
          {SUGGEST_FIELDS.map((key) => (
            <AssessPicker
              key={key}
              source={source}
              path={path}
              agent={agent}
              field={key}
              label={SUGGEST_NAMES[key]}
              suggested
              refused={onBackend}
            />
          ))}
          <button
            type="button"
            disabled={source.readOnly}
            onClick={() => edits.make(...removeAssess(path))}
          >
            Remove assessment
          </button>
        </>
      )}
      <ErrorAt source={source} path={[...path, 'assess']} />
      <FieldProblem reason={edits.reason} />
    </fieldset>
  )
}

/**
 * A picker of the output field that one of the assessment's keys, or with `suggested` one of its
 * `suggest:` keys, names among all of them.
 */
function AssessPicker(
  props: Part & { label: string; refused: boolean } & (
      | { field: AssessField; suggested?: false }
      | { field: SuggestField; suggested: true }
    ),
) {
  const { source, path, agent, label } = props
  const id = useId()
  const at = props.suggested ? ['assess', 'suggest', props.field] : ['assess', props.field]
  const { edits, disabled, problem } = useControl(source, [...path, ...at])
  const chosen = props.suggested
    ? (agent.assess?.suggest[props.field] ?? null)
    : (agent.assess?.[props.field] ?? null)
  const name = (value: string) =>
    props.suggested
      ? setSuggestField(source.text, path, props.field, value)
      : setAssessField(source.text, path, props.field, value)
  const names = assessChoices(
    agent.output.map((output) => output.name),
    chosen,
    props.refused,
  )
  if (names === null) return null
  return (
    <div className="run-stack">
      <label htmlFor={id}>{label}</label>
      <select
        id={id}
        value={chosen ?? ''}
        disabled={disabled}
        onChange={(e) => edits.make(...name(e.target.value))}
      >
        <option value="">None</option>
        {names.map((name) => (
          <option key={name} value={name}>
            {name}
          </option>
        ))}
      </select>
      <ErrorAt source={source} path={[...path, ...at]} />
      <FieldProblem reason={problem} />
    </div>
  )
}

type VerifyProps = {
  source: Source
  path: Path
  /** What the field of the Verify rounds' model is called. */
  modelLabel?: string
}

/**
 * The `verify:` of what is at `path`, an Agent step or a Merge step's `resolve`: the Verify
 * commands, which cdeck runs once the Agent has finished. Each is the command
 * and the folder it runs in; taking out the last takes `verify:` out, with its settings.
 */
export function VerifyCommands({
  source,
  path,
  modelLabel = "Model (the step's by default)",
}: VerifyProps) {
  const commands = readVerify(source.text, path)
  const settings = readVerifySettings(source.text, path)
  const { edits, disabled, problem } = useControl(source, [...path, 'verify'])
  const full = commands.length >= MOST_COMMANDS
  return (
    <fieldset className="side-panel-list">
      <legend>Verify commands</legend>
      <small className="muted">
        Run in the Worktree after the Agent finishes. A failure sends the Agent back to fix it.
      </small>
      {commands.map((command, index) => (
        // By place, so that editing a command keeps what you are about to press.
        <div key={index} className="run-stack side-panel-group">
          <input
            type="text"
            aria-label={`Command ${index + 1}`}
            autoCapitalize="off"
            autoComplete="off"
            value={command.run}
            readOnly={disabled}
            onChange={(e) => edits.type(setVerifyRun(path, index, e.target.value))}
            onBlur={edits.done}
          />
          <input
            type="text"
            aria-label={`Folder of command ${index + 1}`}
            placeholder="Folder (the Worktree's root)"
            autoCapitalize="off"
            autoComplete="off"
            value={command.dir}
            readOnly={disabled}
            onChange={(e) => edits.type(setVerifyDir(path, index, e.target.value))}
            onBlur={edits.done}
          />
          <button
            type="button"
            aria-label={`Remove command ${index + 1}`}
            disabled={disabled}
            onClick={() => edits.make(removeVerifyCommand(source.text, path, index))}
          >
            {commands.length === 1 ? 'Remove command and verify' : 'Remove command'}
          </button>
        </div>
      ))}
      <button
        type="button"
        disabled={disabled || full}
        onClick={() => edits.make(addVerifyCommand(source.text, path))}
      >
        Add command
      </button>
      {commands.length > 0 && (
        <>
          {commands.length === 1 && (
            <small className="muted">
              Removing the only command takes Verify out, with the settings below.
            </small>
          )}
          {(['rounds', 'minutes'] as const).map((key) => (
            <NumberField
              key={key}
              source={source}
              path={[...path, 'verify', key]}
              label={key === 'rounds' ? 'Rounds (1 to 3, default 2)' : 'Minutes (1 to 30, default 10)'}
              value={settings[key] || null}
              inputMode="numeric"
              edit={(typed) => {
                const number = typedNumber(typed)
                return number === undefined ? null : setVerifySetting(path, key, number)
              }}
              refusal="Not a number, so the file is not changed."
            />
          ))}
          <TextField
            source={source}
            path={[...path, 'verify', 'model']}
            label={modelLabel}
            value={settings.model || null}
            optional
          />
        </>
      )}
      <ErrorAt source={source} path={[...path, 'verify']} />
      <FieldProblem reason={problem} />
    </fieldset>
  )
}
