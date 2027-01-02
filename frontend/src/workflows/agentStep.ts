/**
 * The fields of an Agent step: what the file's text says of them, and the edits that change them.
 *
 * The output is a JSON Schema, of which only the fields' names, types, choices and whether they
 * are required are shown. Each edit changes just the keyword it is about, so that the others stay.
 */

// The `.ts` extension lets node's test runner load this file.
import { chooseItem } from './fieldEdits.ts'
import type { Edit, Path } from './yamlEdit.ts'
import { type Mapping, mapping, parseCore, textOr, texts } from './yamlValues.ts'

export type FieldType = 'string' | 'choice' | 'number' | 'integer' | 'boolean' | 'array' | 'object'

const TYPES: FieldType[] = ['string', 'number', 'integer', 'boolean', 'array', 'object']

export type OutputField = {
  name: string
  /** Null where the schema is of a sort that has no name here. */
  type: FieldType | null
  /** The values of a choice, or of another `enum`. */
  values: string[]
  required: boolean
}

export const LIMITS = ['minutes', 'usd', 'turns'] as const

export type Limit = (typeof LIMITS)[number]

/** Every limit an Agent may take: Codex counts `tokens` in place of `usd` and `turns`. */
export type AgentLimit = Limit | 'tokens'

export const AGENT_LIMITS: AgentLimit[] = [...LIMITS, 'tokens']

/** The Thinking levels a step may name, from the least. */
export const THINKING_LEVELS = ['low', 'medium', 'high', 'xhigh', 'max']

export type AgentStep = {
  skill: string | null
  prompt: string | null
  model: string | null
  /** The Thinking level, `low` to `max`, or null for the Agent's own. */
  thinking: string | null
  changesFiles: boolean
  grants: string[]
  /** The names of the Grants the file defines. */
  definedGrants: string[]
  /** The names of the MCP servers the Step takes. */
  mcpServers: string[]
  /** The names of the MCP servers the file defines. */
  definedMcpServers: string[]
  limits: Record<Limit, string | null>
  output: OutputField[]
  /** Output fields and the values that fail the step. */
  failsOn: Record<string, string[]>
  /** Output fields and the values that mean the step is asking. */
  askWhen: Record<string, string[]>
  questions: string | null
  /** The output field that `pull_request.body` names, or null where none is named. */
  pullRequestBody: string | null
  /** The Step's `assess:`, or null where it has none. */
  assess: Assess | null
}

/** What `assess:` names: output fields, but for `when`, which maps fields to values. */
export type Assess = {
  when: Record<string, string[]>
  kind: string | null
  effort: string | null
  areas: string | null
  reason: string | null
  note: string | null
  overlaps: string | null
  /** The output fields `suggest:` names, each null where none is named. */
  suggest: Record<SuggestField, string | null>
}

export const SUGGEST_FIELDS = ['value', 'reason', 'related'] as const

export type SuggestField = (typeof SUGGEST_FIELDS)[number]

export const ASSESS_FIELDS = ['kind', 'effort', 'areas', 'reason', 'note', 'overlaps'] as const

export type AssessField = (typeof ASSESS_FIELDS)[number]

/**
 * The output fields the picker of an `assess:` key offers. Where the Step is `refused` the key, as
 * a Model step with a Backend is the Note and the suggestion fields, only the one the file has, to
 * be taken out; null where it has none, and there is nothing to show.
 */
export function assessChoices(
  fields: string[],
  chosen: string | null,
  refused: boolean,
): string[] | null {
  if (refused && chosen === null) return null
  return [...new Set([...(refused ? [] : fields), ...(chosen ? [chosen] : [])])]
}

/** What is at the keys, one inside the other. */
const get = (value: unknown, keys: Path): unknown =>
  keys.reduce<unknown>((node, key) => (node as Mapping | null | undefined)?.[String(key)], value)

/** The file and the Step at `path` of it, with aliases followed. */
function read(text: string, path: Path): { file: Mapping; step: Mapping } {
  const document = parseCore(text)
  const file = mapping(document.toJS({ maxAliasCount: -1 }))
  return { file, step: mapping(get(file, path)) }
}

function fieldType(schema: Mapping): FieldType | null {
  if ('enum' in schema && (schema.type === undefined || schema.type === 'string')) return 'choice'
  return TYPES.find((type) => type === schema.type) ?? null
}

function outputFields(output: Mapping): OutputField[] {
  const required = texts(output.required)
  return Object.entries(mapping(output.properties)).map(([name, schema]) => ({
    name,
    type: fieldType(mapping(schema)),
    values: texts(mapping(schema).enum),
    required: required.includes(name),
  }))
}

const valuesByField = (value: unknown): Record<string, string[]> =>
  Object.fromEntries(Object.entries(mapping(value)).map(([key, item]) => [key, texts(item)]))

/** The required choice fields: what `ask.when` and `assess.when` can test. */
export const requiredChoices = (output: OutputField[]): OutputField[] =>
  output.filter((field) => field.required && (field.type === 'choice' || field.values.length > 0))

export function readAgent(text: string, path: Path): AgentStep {
  const { file, step } = read(text, path)
  const limits = mapping(step.limits)
  const ask = mapping(step.ask)
  return {
    skill: textOr(step.skill),
    prompt: textOr(step.prompt),
    model: textOr(step.model),
    thinking: textOr(step.thinking),
    changesFiles: step.changes_files !== false,
    grants: texts(step.grants),
    definedGrants: Object.keys(mapping(file.grants)),
    mcpServers: texts(step.mcp_servers),
    definedMcpServers: Object.keys(mapping(file.mcp_servers)),
    limits: {
      minutes: textOr(limits.minutes),
      usd: textOr(limits.usd),
      turns: textOr(limits.turns),
    },
    output: outputFields(mapping(step.output)),
    failsOn: valuesByField(step.fails_on),
    askWhen: valuesByField(ask.when),
    questions: textOr(ask.questions),
    pullRequestBody: textOr(mapping(step.pull_request).body),
    assess: 'assess' in step ? readAssess(mapping(step.assess)) : null,
  }
}

function readAssess(assess: Mapping): Assess {
  return {
    when: valuesByField(assess.when),
    kind: textOr(assess.kind),
    effort: textOr(assess.effort),
    areas: textOr(assess.areas),
    reason: textOr(assess.reason),
    note: textOr(assess.note),
    overlaps: textOr(assess.overlaps),
    suggest: {
      value: textOr(mapping(assess.suggest).value),
      reason: textOr(mapping(assess.suggest).reason),
      related: textOr(mapping(assess.suggest).related),
    },
  }
}

/**
 * Take out what is at the keys under the Step, and with it each mapping that held nothing else,
 * but for the first `floor` keys, which stay however empty.
 */
function drop(step: Mapping, path: Path, keys: string[], floor = 1): Edit {
  let depth = keys.length
  while (depth > floor && Object.keys(mapping(get(step, keys.slice(0, depth - 1)))).length === 1) {
    depth--
  }
  return { op: 'remove', path: [...path, ...keys.slice(0, depth)] }
}

/** A Step changes files unless told otherwise, so only that is written. */
export const setChangesFiles = (path: Path, changes: boolean): Edit =>
  changes
    ? { op: 'remove', path: [...path, 'changes_files'] }
    : { op: 'set', path: [...path, 'changes_files'], value: false }

export function chooseGrant(text: string, path: Path, name: string, chosen: boolean): Edit[] {
  const { step } = read(text, path)
  return choose(step, path, ['grants'], name, chosen)
}

/** Tick or untick one of the file's MCP servers on the Step. */
export function chooseMcpServer(text: string, path: Path, name: string, chosen: boolean): Edit[] {
  const { step } = read(text, path)
  return choose(step, path, ['mcp_servers'], name, chosen)
}

/** Put a value in the list at the keys, or take it from there. */
function choose(step: Mapping, path: Path, keys: string[], value: string, chosen: boolean): Edit[] {
  const values = texts(get(step, keys))
  return chooseItem([...path, ...keys], values, value, chosen, drop(step, path, keys))
}

/** The number typed, null where nothing is, or undefined where it is no plain number. */
export function typedNumber(typed: string): number | null | undefined {
  const written = typed.trim()
  if (written === '') return null
  if (!/^-?(\d+\.?\d*|\.\d+)$/.test(written)) return undefined
  const number = Number(written)
  // One so large or small as to be written with an exponent would be read as text.
  return String(number).includes('e') ? undefined : number
}

export function setLimit(
  text: string,
  path: Path,
  limit: AgentLimit,
  value: number | null,
): Edit {
  if (value !== null) return { op: 'set', path: [...path, 'limits', limit], value }
  const { step } = read(text, path)
  return limit in mapping(step.limits)
    ? drop(step, path, ['limits', limit])
    : { op: 'remove', path: [...path, 'limits', limit] }
}

// The output's fields.

const property = (path: Path, name: string): Path => [...path, 'output', 'properties', name]

/** Add a text field, required, under a name that is free, to be renamed. */
export function addOutputField(text: string, path: Path): Edit[] {
  const { step } = read(text, path)
  const taken = Object.keys(mapping(get(step, ['output', 'properties'])))
  let number = 1
  while (taken.includes(`field${number}`)) number++
  const name = `field${number}`
  const field = { type: 'string' }
  if (Object.keys(mapping(step.output)).length === 0) {
    const output = {
      type: 'object',
      required: [name],
      properties: { [name]: field },
    }
    return [{ op: 'set', path: [...path, 'output'], value: output }]
  }
  return [
    { op: 'set', path: property(path, name), value: field },
    ...choose(step, path, ['output', 'required'], name, true),
  ]
}

/** Why an output field can't be called `name`, or null where it may be. */
function outputNameProblem(name: string): string | null {
  if (name === '') return 'An output field needs a name.'
  // Such a key is listed before the others, so the field would move as it is typed.
  return /^\d+$/.test(name) ? "An output field's name isn't only digits." : null
}

/** The edits that give a field the name as it stands in its box, or why it can't have it. */
export const nameOutputField = (
  text: string,
  path: Path,
  from: string,
  to: string,
): Edit[] | string => outputNameProblem(to) ?? renameOutputField(text, path, from, to)

/** Rename a field, in `required`, `fails_on`, `ask`, `assess`, `pull_request`, `findings` and `settles` too. */
export function renameOutputField(text: string, path: Path, from: string, to: string): Edit[] {
  if (to === '' || to === from) return []
  const { step } = read(text, path)
  const rename = (...keys: string[]): Edit[] =>
    from in mapping(get(step, keys)) ? [{ op: 'rename', path: [...path, ...keys, from], to }] : []
  const set = (keys: Path): Edit => ({
    op: 'set',
    path: [...path, ...keys],
    value: to,
  })
  return [
    ...rename('output', 'properties'),
    ...texts(get(step, ['output', 'required'])).flatMap((name, index) =>
      name === from ? [set(['output', 'required', index])] : [],
    ),
    ...rename('fails_on'),
    ...rename('ask', 'when'),
    ...(textOr(get(step, ['ask', 'questions'])) === from ? [set(['ask', 'questions'])] : []),
    ...(textOr(get(step, ['pull_request', 'body'])) === from
      ? [set(['pull_request', 'body'])]
      : []),
    ...(textOr(step.findings) === from ? [set(['findings'])] : []),
    ...(textOr(get(step, ['settles', 'from'])) === from ? [set(['settles', 'from'])] : []),
    ...rename('assess', 'when'),
    ...ASSESS_FIELDS.flatMap((key) =>
      textOr(get(step, ['assess', key])) === from ? [set(['assess', key])] : [],
    ),
    ...SUGGEST_FIELDS.flatMap((key) =>
      textOr(get(step, ['assess', 'suggest', key])) === from
        ? [set(['assess', 'suggest', key])]
        : [],
    ),
  ]
}

export function setFieldType(text: string, path: Path, name: string, type: FieldType): Edit[] {
  const { step } = read(text, path)
  const schema = mapping(get(step, ['output', 'properties', name]))
  const was = fieldType(schema)
  if (was === type) return []
  const at = property(path, name)
  const written: Edit = {
    op: 'set',
    path: [...at, 'type'],
    value: type === 'choice' ? 'string' : type,
  }
  if (type === 'choice') {
    // An `enum` that is there already, such as of numbers, stays.
    return 'enum' in schema ? [written] : [written, { op: 'set', path: [...at, 'enum'], value: [] }]
  }
  // The values go with the choice that they were of.
  return was === 'choice' ? [written, { op: 'remove', path: [...at, 'enum'] }] : [written]
}

export function setRequired(text: string, path: Path, name: string, required: boolean): Edit[] {
  const { step } = read(text, path)
  return choose(step, path, ['output', 'required'], name, required)
}

/** Take a field out, and the output with it where nothing but such fields was written. */
export function removeOutputField(text: string, path: Path, name: string): Edit[] {
  const { step } = read(text, path)
  const output = mapping(step.output)
  const only = (names: string[]) => names.every((other) => other === name)
  const last = only(Object.keys(mapping(output.properties)))
  const shown = ['type', 'required', 'properties']
  if (last && only(texts(output.required)) && Object.keys(output).every((k) => shown.includes(k))) {
    return [{ op: 'remove', path: [...path, 'output'] }]
  }
  return [
    ...choose(step, path, ['output', 'required'], name, false),
    {
      op: 'remove',
      path: last ? [...path, 'output', 'properties'] : property(path, name),
    },
  ]
}

// The values of `fails_on`, of `ask.when` and of `assess.when`.

export type ValueList = 'failsOn' | 'askWhen' | 'assessWhen'

const VALUE_LISTS: Record<ValueList, string[]> = {
  failsOn: ['fails_on'],
  askWhen: ['ask', 'when'],
  assessWhen: ['assess', 'when'],
}

/** How many keys down an emptied list is taken out from: an `assess`'s `when` is required, so stays. */
const listFloor = (list: ValueList): number => (list === 'assessWhen' ? 3 : 1)

/** Where the values of one output field stand. */
export const valuesPath = (path: Path, list: ValueList, field: string): Path => [
  ...path,
  ...VALUE_LISTS[list],
  field,
]

export function chooseValue(
  text: string,
  path: Path,
  list: ValueList,
  field: string,
  value: string,
  chosen: boolean,
): Edit[] {
  const { step } = read(text, path)
  const keys = [...VALUE_LISTS[list], field]
  return chooseItem(
    [...path, ...keys],
    texts(get(step, keys)),
    value,
    chosen,
    drop(step, path, keys, listFloor(list)),
  )
}

/** Take out the value at a place, and with the last of them the field's entry. */
export function removeValue(
  text: string,
  path: Path,
  list: ValueList,
  field: string,
  index: number,
): Edit[] {
  const { step } = read(text, path)
  const keys = [...VALUE_LISTS[list], field]
  if (texts(get(step, keys)).length === 1) return [drop(step, path, keys, listFloor(list))]
  return [{ op: 'remove', path: [...path, ...keys, index] }]
}

/** Name the field that holds the questions, or none with an empty `field`. */
export function setQuestions(text: string, path: Path, field: string): Edit[] {
  if (field !== '') return [{ op: 'set', path: [...path, 'ask', 'questions'], value: field }]
  const { step } = read(text, path)
  return 'questions' in mapping(step.ask) ? [drop(step, path, ['ask', 'questions'])] : []
}

/**
 * Name the field that holds the Pull request's description, which makes the Step write it; an
 * empty `field` takes the whole `pull_request` out.
 */
export function setPullRequestBody(text: string, path: Path, field: string): Edit[] {
  if (field !== '') return [{ op: 'set', path: [...path, 'pull_request', 'body'], value: field }]
  const { step } = read(text, path)
  return 'pull_request' in step ? [{ op: 'remove', path: [...path, 'pull_request'] }] : []
}

// The Step's `assess:`.

/** An empty `assess:` with its required keys and a kind, to be filled in. */
export const addAssess = (path: Path): Edit[] => [
  {
    op: 'set',
    path: [...path, 'assess'],
    value: { when: {}, kind: '', reason: '' },
  },
]

export const removeAssess = (path: Path): Edit[] => [{ op: 'remove', path: [...path, 'assess'] }]

/** Optional keys, which naming no field takes out. */
const OPTIONAL_FIELDS: AssessField[] = ['effort', 'areas', 'note', 'overlaps']

/**
 * Name the output field that is the assessment's `kind`, `effort`, `areas`, `reason`, `note` or
 * `overlaps`; none clears it, where the key is optional.
 */
export function setAssessField(text: string, path: Path, key: AssessField, field: string): Edit[] {
  if (field !== '' || !OPTIONAL_FIELDS.includes(key)) {
    return [{ op: 'set', path: [...path, 'assess', key], value: field }]
  }
  const { step } = read(text, path)
  return key in mapping(step.assess) ? [{ op: 'remove', path: [...path, 'assess', key] }] : []
}

/**
 * Name the output field that is `suggest`'s `value`, `reason` or `related`. None takes the key out,
 * and `suggest:` with it once it names nothing.
 */
export function setSuggestField(
  text: string,
  path: Path,
  key: SuggestField,
  field: string,
): Edit[] {
  const keys = ['assess', 'suggest', key]
  if (field !== '') return [{ op: 'set', path: [...path, ...keys], value: field }]
  const { step } = read(text, path)
  return key in mapping(get(step, ['assess', 'suggest'])) ? [drop(step, path, keys)] : []
}
