/**
 * Changes to the shape of a Workflow: text in, text out, with where the Step in hand then stands.
 */
import { branchesOf, type Path, readStepTree, type StepKind, type StepList, type TreeStep } from './stepTree.ts'
import { type Edit, editYaml, type Value } from './yamlEdit.ts'

/** The text changed, and the Step to have open afterwards if any; or why it isn't changed. */
export type Reshaped =
  | { text: string; open: Path | null; reason: null }
  | { text: null; open: null; reason: string }

function reshaped(text: string, edit: Edit | Edit[], open: Path | null): Reshaped {
  const result = editYaml(text, ...[edit].flat())
  return result.text === null
    ? { text: null, open: null, reason: result.reason }
    : { text: result.text, open, reason: null }
}

/** The fields a new Step is written with, all empty. An Agent, Task or Merge step needs none. */
const EMPTY_FIELDS = {
  agent: {},
  model: {},
  condition: { value: '', cases: {}, otherwise: [] },
  repeat: { max: 2, until: { value: '', in: [] }, steps: [] },
  issue: { comment: '' },
  task: {},
  notify: { message: '' },
  gate: { message: '', answers: [] },
  delegate: { tasks: '', workflow: '', approved_by: '' },
  join: { delegate: '' },
  combine: { join: '' },
  merge: {},
} satisfies Partial<Record<StepKind, Record<string, Value>>>

/** The kinds of Step the editor adds. */
export type AddableKind = keyof typeof EMPTY_FIELDS

/** Every kind the editor adds, in the order of the table above. */
export const ADDABLE = Object.keys(EMPTY_FIELDS) as AddableKind[]

function stepIds(list: StepList): string[] {
  return list.steps.flatMap((step) => [
    step.id,
    ...branchesOf(step).flatMap(stepIds),
  ])
}

/** How many Steps there are in a list, those in branches included. */
export const stepCount = (list: StepList) => stepIds(list).length

/** An id no Step of the tree has. */
function newStepId(tree: StepList, kind: AddableKind): string {
  const taken = new Set(stepIds(tree))
  let n = 1
  while (taken.has(`${kind}-${n}`)) n++
  return `${kind}-${n}`
}

/** The Step at `path` changed places with the one before or after it in its list. */
export function moveStep(text: string, path: Path, by: -1 | 1): Reshaped {
  const index = path.at(-1) as number
  const result = reshaped(text, { op: 'move', path, by }, path)
  // At an end of its list the Step stays, and so does the text.
  if (result.text === null || result.text === text) return result
  return { ...result, open: [...path.slice(0, -1), index + by] }
}

export function deleteStep(text: string, path: Path): Reshaped {
  return reshaped(text, { op: 'remove', path }, null)
}

const counted = (steps: number) => (steps === 1 ? 'the 1 Step' : `the ${steps} Steps`)

/** What to tell before a Step with branches is deleted, or null where nothing goes with it. */
export function deletionWarning(step: TreeStep): string | null {
  if (step.kind === 'repeat') {
    const within = branchesOf(step).flatMap(stepIds).length
    return within === 0 ? null : `Delete ${step.id}? ${counted(within)} in it go${within === 1 ? 'es' : ''} with it.`
  }
  if (step.kind !== 'condition') return null
  const within = step.branches.flatMap(stepIds).length
  // A new Condition has nothing but an empty `otherwise`.
  if (within === 0 && step.branches.every((branch) => branch.otherwise)) return null
  const them = within ? `, and ${counted(within)} in them` : ''
  return `Delete ${step.id}? Its branches go with it${them}.`
}

/** A new Step of a kind put into the list of Steps at `list`, at `index`. */
export function addStep(text: string, list: Path, index: number, kind: AddableKind): Reshaped {
  const reading = readStepTree(text)
  if (!reading.tree) return { text: null, open: null, reason: reading.reason }
  const value = { id: newStepId(reading.tree, kind), type: kind, ...EMPTY_FIELDS[kind] }
  return reshaped(text, { op: 'insert', path: list, index, value, block: true }, [...list, index])
}

/** A Pattern as `GET /api/workflow-patterns` serves it; only what insertion reads. */
export type PatternShape = {
  steps: { [key: string]: unknown }[]
  wired: { step: string; field: string; to: string; suffix?: string }[]
  empty: { step: string; field: string }[]
}

/** What a required field is written as while it is empty. */
const EMPTY_VALUES: Record<string, Value> = { answers: [], cases: {}, otherwise: [] }

/** The order a Step's keys are written in: the rest keep the order they have, after these. */
const KEY_ORDER = ['id', 'type', 'value', 'message', 'answers', 'prompt']

/** Every Step of `steps` with its branches', depth first, each as written in the Pattern. */
function patternSteps(steps: unknown[]): Record<string, unknown>[] {
  return steps.flatMap((step) => {
    const held = step as Record<string, unknown>
    const cases = Object.values((held.cases ?? {}) as Record<string, unknown[]>).flat()
    return [held, ...patternSteps([...cases, ...((held.otherwise ?? []) as unknown[])])]
  })
}

/** `id` if free, else the first of `id_2`, `id_3`... that is. */
function freeId(id: string, taken: Set<string>): string {
  let made = id
  for (let n = 2; taken.has(made); n++) made = `${id}_${n}`
  taken.add(made)
  return made
}

/** A copy of a Step of a Pattern with its ids made as `ids` says, and its empty fields written. */
function made(step: Record<string, unknown>, pattern: PatternShape, ids: Map<string, string>): Value {
  const own = String(step.id)
  const copy = structuredClone(step) as Record<string, Value>
  copy.id = ids.get(own) as string
  for (const { step: at, field, to, suffix } of pattern.wired) {
    if (at === own) copy[field] = `${ids.get(to)}${suffix ?? ''}`
  }
  for (const { step: at, field } of pattern.empty) {
    if (at !== own) continue
    const keys = field.split('.')
    let held = copy
    for (const key of keys.slice(0, -1)) {
      held[key] ??= {}
      held = held[key] as Record<string, Value>
    }
    const last = keys[keys.length - 1]
    held[last] ??= EMPTY_VALUES[last] ?? ''
  }
  const branches = (list: unknown): Value =>
    (list as Record<string, unknown>[]).map((inner) => made(inner, pattern, ids))
  if (step.cases) {
    const cases = step.cases as Record<string, unknown>
    copy.cases = Object.fromEntries(Object.entries(cases).map(([name, list]) => [name, branches(list)]))
  }
  if (Array.isArray(step.otherwise) && step.otherwise.length > 0) copy.otherwise = branches(step.otherwise)
  // A key the Pattern left out is written where the editor writes it: `value` before the branches.
  const rank = (key: string) => (KEY_ORDER.includes(key) ? KEY_ORDER.indexOf(key) : KEY_ORDER.length)
  return Object.fromEntries(Object.entries(copy).sort(([a], [b]) => rank(a) - rank(b)))
}

/**
 * A Pattern's Steps put into the list at `list`, from `index`. Each gets an id no Step of the file
 * has, the wired fields name those ids, and the other required fields are written empty.
 */
export function insertPattern(text: string, list: Path, index: number, pattern: PatternShape): Reshaped {
  const reading = readStepTree(text)
  if (!reading.tree) return { text: null, open: null, reason: reading.reason }
  const taken = new Set(stepIds(reading.tree))
  const ids = new Map<string, string>()
  for (const step of patternSteps(pattern.steps)) {
    const id = String(step.id)
    ids.set(id, freeId(id, taken))
  }
  const edits: Edit[] = pattern.steps.map((step, offset) => ({
    op: 'insert',
    path: list,
    index: index + offset,
    value: made(step, pattern, ids),
    block: true,
  }))
  return reshaped(text, edits, [...list, index])
}
