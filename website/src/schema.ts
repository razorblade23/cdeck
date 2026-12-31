// The field tables of the Step pages and the Grants page, read from the Workflow schema cdeck publishes. A field
// added there shows here at the next build.
import schema from '../../backend/src/cdeck/workflows/schema.json'

type Spec = {
  $ref?: string
  type?: string | string[]
  enum?: unknown[]
  const?: unknown
  default?: unknown
  pattern?: string
  description?: string
  minimum?: number
  maximum?: number
  exclusiveMinimum?: number
  minItems?: number
  maxItems?: number
  items?: Spec
  anyOf?: Spec[]
  required?: string[]
  properties?: Record<string, Spec | boolean>
  additionalProperties?: Spec | boolean
}

export type Field = {
  name: string
  required: boolean
  type: string
  description: string
}

const defs = schema.$defs as unknown as Record<string, Spec>

/** Blocks with a table of their own, `<StepFields kind="guard" />`, so not listed under a field. */
const NAMED_BLOCKS = ['guard', 'when', 'verify', 'resolve']

function at(ref: string): Spec {
  let found: unknown = schema
  for (const part of ref.replace(/^#\//, '').split('/')) found = (found as Record<string, unknown>)?.[part]
  if (!found) throw new Error(`The Workflow schema has no ${ref}`)
  return found as Spec
}

/** The spec with its `$ref` followed. What stands beside the `$ref` wins. */
function resolved({ $ref, ...own }: Spec): Spec {
  return $ref ? { ...resolved(at($ref)), ...own } : own
}

const named = ($ref: string | undefined) => $ref?.replace('#/$defs/', '')

const code = (value: unknown) => `\`${String(value)}\``

function list(words: string[], last: string) {
  return words.length < 2 ? words.join('') : `${words.slice(0, -1).join(', ')} ${last} ${words.at(-1)}`
}

const NUMBERS: Record<string, string> = { integer: 'whole number', number: 'number' }

function typeName(spec: Spec): string {
  const ref = named(spec.$ref)
  if (ref === 'name') return 'name'
  if (ref === 'steps' || ref === 'stepList') return 'list of Steps'
  if (ref && NAMED_BLOCKS.includes(ref)) return `a \`${ref}\` block`
  const found = resolved(spec)
  if (found.enum) return list(found.enum.map(code), 'or')
  if (found.const !== undefined) return code(found.const)
  // An object's `anyOf` only says which of its keys it needs.
  if (found.anyOf && !found.type) return list(found.anyOf.map(typeName), 'or')
  // One value of a shape, or a list of them.
  if (Array.isArray(found.type) && found.properties) {
    // A mapping, which a value may also write short as one text.
    const shapes = (['string', 'object'] as const).filter((type) => found.type!.includes(type))
    const one = shapes.map((type) => typeName({ ...found, type })).join(' or ')
    return found.type.includes('array') ? `${one}, or a list of those` : one
  }
  if (Array.isArray(found.type)) {
    const words: Record<string, string> = { string: 'text', boolean: 'true or false', number: 'number' }
    return list(
      found.type.map((type) => words[type] ?? type),
      'or',
    )
  }
  switch (found.type) {
    case 'string':
      return found.pattern?.includes('\\.') ? '`<step>.<field>`' : 'text'
    case 'boolean':
      return 'true or false'
    case 'integer':
    case 'number': {
      const word = NUMBERS[found.type]
      if (found.maximum !== undefined) return `${word} from ${found.minimum} to ${found.maximum}`
      if (found.minimum !== undefined) return `${word}, ${found.minimum} or more`
      if (found.exclusiveMinimum !== undefined) return `${word} above ${found.exclusiveMinimum}`
      return word
    }
    case 'array': {
      const count = found.maxItems
        ? `, ${found.minItems ?? 0} to ${found.maxItems} of them`
        : found.minItems
          ? `, at least ${found.minItems}`
          : ''
      const item = typeName(found.items ?? {})
      return `list of ${item === 'name' ? 'names' : item}${count}`
    }
    default: {
      const values = found.additionalProperties
      if (values && typeof values === 'object') return `mapping of names to ${typeName(values)}`
      // An Agent's `output` is a JSON Schema of your own.
      if ((found.properties?.type as Spec | undefined)?.const === 'object') return 'JSON Schema of an object'
      const keys = Object.entries(found.properties ?? {}).map(
        ([name]) => `${code(name)}${found.required?.includes(name) ? '' : ' (optional)'}`,
      )
      return keys.length > 0 ? `mapping with ${list(keys, 'and')}` : 'mapping'
    }
  }
}

function describe(spec: Spec): string {
  const text = (spec.description ?? resolved(spec).description ?? '').replace(/ \(ADR-\d+(, ADR-\d+)*\)/g, '')
  const fallback = resolved(spec).default
  return fallback === undefined ? text : `${text} Default: ${code(fallback)}.`
}

function fieldsOf(spec: Spec, prefix: string): Field[] {
  return Object.entries(spec.properties ?? {}).flatMap(([key, given]) => {
    if (given === false) return []
    // `true`, as `id` and `type` are in a Step kind, means: as every Step has it.
    const field = given === true ? (defs.step.properties?.[key] as Spec) : given
    const name = `${prefix}${key}`
    const row = {
      name,
      required: spec.required?.includes(key) ?? false,
      type: typeName(field),
      description: describe(field),
    }
    // A named block has its own table, Steps have their own pages, and `output` is your schema.
    const ref = named(field.$ref)
    if ((ref && [...NAMED_BLOCKS, 'steps', 'stepList'].includes(ref)) || key === 'output') return [row]
    const found = resolved(field)
    // A field with properties of its own may also be a list of such: its rows are those.
    const items = found.properties ? undefined : found.items
    return [row, ...fieldsOf(items ? resolved(items) : found, items ? `${name}[].` : `${name}.`)]
  })
}

/** The fields of a Step kind, or of a definition Steps share (`guard`, `when`, `verify`,
 * `resolve`, `grant`). Throws, which fails the build, for any other name.
 */
export function fields(kind: string): Field[] {
  const definition = Object.hasOwn(defs, kind) ? defs[kind] : undefined
  if (!definition?.properties) throw new Error(`The Workflow schema has no Step kind or block '${kind}'`)
  const kinds = (defs.step.properties?.type as Spec).enum ?? []
  if (!kinds.includes(kind)) return fieldsOf(definition, '')
  const required = [...(defs.step.required ?? []), ...(definition.required ?? [])]
  return fieldsOf(
    {
      required,
      // `id` and `type` first, whatever the kind's own definition lists.
      properties: { id: true, type: true, ...definition.properties },
    },
    '',
  ).map((field) => (field.name === 'type' ? { ...field, type: code(kind) } : field))
}

/** The names of which a kind or block needs at least one, such as a Task step's `add`. */
export function oneOf(kind: string): string[] {
  const either = defs[kind]?.anyOf ?? []
  return either.flatMap((choice) => choice.required ?? []).map(code)
}
