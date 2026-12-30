/**
 * Renaming a Step's id as one change to the file's text: the id itself and every field that names
 * the Step. `fails_on` and `assess` name fields of the Step's own `output`, never another Step, so
 * they hold nothing to rewrite. What can't be rewritten safely, such as a reference inside an
 * anchor, is refused with a pointer to the YAML view.
 */
// The `.ts` extension lets node's test runner load this file.
import type { KindSchema, SchemaNode } from './kindChoices.ts'
import { type Edit, type Path, whyNotEditable } from './yamlEdit.ts'
import { isMapping, mapping, parseCore } from './yamlValues.ts'

/** What a Step id may be, as in `workflow.schema.json`. */
const ALLOWED = /^[A-Za-z][A-Za-z0-9_-]*$/

/** The fields whose text may hold `{{ }}` references, as in `TEXT_FIELDS` of `files.py`. */
const TEXT_FIELDS = ['prompt', 'message', 'comment', 'note']

/**
 * The fields of each kind that name a Step, either as `<step>` or as `<step>.<field>`. `*` stands
 * for each item of a list.
 */
export type NamingFields = Record<string, string[][]>

function marked(field: unknown, path: string[], shared: KindSchema['$defs']): string[][] {
  if (typeof field !== 'object' || field === null) return []
  const own = field as SchemaNode
  // A whole definition referred to counts as written here; the field's own keys win.
  const node = { ...shared?.[own.$ref?.replace('#/$defs/', '') ?? ''], ...own }
  return [
    ...(node['x-names-step'] ? [path] : []),
    ...Object.entries(node.properties ?? {}).flatMap(([name, child]) => marked(child, [...path, name], shared)),
    ...(node.items ? marked(node.items, [...path, '*'], shared) : []),
  ]
}

/** The fields that name a Step, as the served Workflow schema marks them (`x-names-step`). */
export function namingFields(schema: KindSchema): NamingFields {
  const found: NamingFields = {}
  for (const [kind, definition] of Object.entries(schema.$defs ?? {})) {
    const paths = marked(definition, [], schema.$defs)
    if (paths.length > 0) found[kind] = paths
  }
  return found
}

const REFERENCE = /\{\{(.*?)\}\}/gs

/** `text` with the Step `from` named `to` in each `{{ }}` of it. */
function renameReferences(text: string, from: string, to: string): string {
  return text.replace(REFERENCE, (whole, inner: string) => {
    const lead = inner.length - inner.trimStart().length
    const name = inner.trimStart().trimEnd().split('.', 1)[0]
    return name === from ? `{{${inner.slice(0, lead)}${to}${inner.slice(lead + from.length)}}}` : whole
  })
}

/** `value` as the name of a Step, with a field after it or not, renamed; null if it isn't `from`. */
function renameNaming(value: unknown, from: string, to: string): string | null {
  if (typeof value !== 'string') return null
  const [name, ...field] = value.split('.')
  return name === from ? [to, ...field].join('.') : null
}

type Found = { path: Path; step: Record<string, unknown> }

function stepsOf(list: unknown, at: Path, found: Found[]): void {
  if (!Array.isArray(list)) return
  list.forEach((item, index) => {
    if (!isMapping(item)) return
    const path = [...at, index]
    found.push({ path, step: item })
    if (item.type === 'repeat') stepsOf(item.steps, [...path, 'steps'], found)
    if (item.type !== 'condition') return
    for (const [name, branch] of Object.entries(mapping(item.cases))) {
      stepsOf(branch, [...path, 'cases', name], found)
    }
    stepsOf(item.otherwise, [...path, 'otherwise'], found)
  })
}

/** What stands at `keys`, with where it stands: each item of a list where they say `*`. */
function standing(value: unknown, keys: string[], at: Path): { path: Path; value: unknown }[] {
  if (keys.length === 0) return [{ path: at, value }]
  const [key, ...rest] = keys
  if (key !== '*') return standing(mapping(value)[key], rest, [...at, key])
  return Array.isArray(value) ? value.flatMap((item, i) => standing(item, rest, [...at, i])) : []
}

/** Why `to` can't be an id, or null. */
function idProblem(to: string): string | null {
  if (to.trim() === '') return 'A Step needs an id.'
  if (!ALLOWED.test(to)) {
    return 'An id begins with a letter and holds only letters, digits, hyphens and underscores.'
  }
  return null
}

/**
 * The edits that give the Step `from` the id `to` and follow every reference to it, or why they
 * can't be made. Where `to` is `from`, none. `naming` is what `namingFields` read of the schema.
 */
export function renameStepId(
  text: string,
  from: string,
  to: string,
  naming: NamingFields,
): Edit[] | string {
  const problem = idProblem(to)
  if (problem) return problem
  let document: unknown
  try {
    const parsed = parseCore(text)
    if (parsed.errors.length > 0) throw new Error('unreadable')
    document = parsed.toJS()
  } catch {
    return "The file can't be read as YAML, so edit it in the YAML view."
  }
  const steps: Found[] = []
  stepsOf(mapping(document).steps, ['steps'], steps)
  if (!steps.some(({ step }) => step.id === from)) return `No Step has the id ${from}.`
  if (to === from) return []
  if (steps.some(({ step }) => step.id === to)) return `Another Step already has the id ${to}.`

  const edits: Edit[] = []
  const write = (path: Path, value: string) => edits.push({ op: 'set', path, value })
  for (const { path, step } of steps) {
    if (step.id === from) write([...path, 'id'], to)
    for (const field of TEXT_FIELDS) {
      const value = step[field]
      if (typeof value !== 'string') continue
      const made = renameReferences(value, from, to)
      if (made !== value) write([...path, field], made)
    }
    for (const keys of naming[String(step.type)] ?? []) {
      for (const found of standing(step, keys, path)) {
        const made = renameNaming(found.value, from, to)
        if (made !== null) write(found.path, made)
      }
    }
  }
  for (const edit of edits) {
    const path = (edit as { path: Path }).path
    const why = whyNotEditable(text, path)
    if (why) return why
  }
  return edits
}
