/**
 * Which values the Steps of a Workflow have made by the time a Step of it runs, as cdeck's own
 * check of the file works it out: only a Step certain to have run before it counts. Those are the
 * Steps before it in its list, and the ones before each Condition around it. What is made inside a
 * branch is not read after the Condition, and a Step reads nothing of itself. `issue` and
 * `task.title`, which are there for every Step, are not listed.
 */
// The `.ts` extension lets node's test runner load this file.
import type { Path } from './stepTree'
import { type Mapping, mapping, parseCore } from './yamlValues.ts'

export type ReadableValue = {
  step: string
  field: string
  /** The values a Condition's cases may have, or null where no Condition may read this one. */
  choices: string[] | null
}

const list = (value: unknown): unknown[] => (Array.isArray(value) ? value : [])

/** A choice as a Condition matches it, which is by its text. */
const choices = (values: unknown): string[] | null =>
  Array.isArray(values) ? [...new Set(values.filter((v) => v !== null).map(String))] : null

/** The names of a Gate's answers, each written as a name or as `{answer, does}`. */
const answerNames = (values: unknown): string[] | null =>
  Array.isArray(values)
    ? choices(values.map((v) => (typeof v === 'object' && v !== null ? mapping(v).answer : v)))
    : null

/** What one Step makes for the Steps after it. */
function made(step: Mapping): ReadableValue[] {
  const id = String(step.id)
  if (step.type === 'gate') {
    return [
      { step: id, field: 'answer', choices: answerNames(step.answers) },
      { step: id, field: 'note', choices: null },
    ]
  }
  if (step.type !== 'agent' && step.type !== 'model') return []
  // A Run goes on past a failed description step, so no other Step may name its fields.
  if ('pull_request' in step) return []
  const output = mapping(step.output)
  const required = list(output.required)
  return Object.entries(mapping(output.properties)).map(([field, schema]) => ({
    step: id,
    field,
    choices: required.includes(field) ? choices(mapping(schema).enum) : null,
  }))
}

function read(text: string): unknown {
  try {
    return parseCore(text).toJS()
  } catch {
    // Text that can't be read, such as an alias with no anchor.
    return null
  }
}

/** The values there are for the Step at `path`, in the order they are made. */
export function readableValues(text: string, path: Path): ReadableValue[] {
  /** By Step id: of two Steps with one id, the later is the one read. */
  const known = new Map<string, ReadableValue[]>()
  let steps = list(mapping(read(text)).steps)
  // `steps`, an index, then for each branch gone into `cases` and a name, or `otherwise`, and
  // an index.
  for (let depth = 1; depth < path.length; ) {
    const index = path[depth] as number
    for (const step of steps.slice(0, index).map(mapping)) {
      if (step.type === 'agent' || step.type === 'model' || step.type === 'gate') known.set(String(step.id), made(step))
      // What a Repeat's body made is read after it, from the last Pass.
      if (step.type === 'repeat') {
        for (const inner of list(step.steps).map(mapping)) {
          if (inner.type === 'agent' || inner.type === 'model' || inner.type === 'gate') known.set(String(inner.id), made(inner))
        }
      }
    }
    const step = mapping(steps[index])
    // A Repeat's body is one list, `steps`; a Condition's branches are `cases` and `otherwise`.
    const body = path[depth + 1] === 'steps'
    const otherwise = path[depth + 1] === 'otherwise'
    steps = list(body ? step.steps : otherwise ? step.otherwise : mapping(step.cases)[String(path[depth + 2])])
    depth += body || otherwise ? 2 : 3
  }
  return [...known.values()].flat()
}
