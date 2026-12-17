/**
 * Changes to the shape of a Workflow: text in, text out, with where the Step in hand then stands.
 */
import { type Path, readStepTree, type StepKind, type StepList, type TreeStep } from './stepTree.ts'
import { type Edit, editYaml, type Value } from './yamlEdit.ts'

/** The text changed, and the Step to have open afterwards if any; or why it isn't changed. */
export type Reshaped =
  | { text: string; open: Path | null; reason: null }
  | { text: null; open: null; reason: string }

function reshaped(text: string, edit: Edit, open: Path | null): Reshaped {
  const result = editYaml(text, edit)
  return result.text === null
    ? { text: null, open: null, reason: result.reason }
    : { text: result.text, open, reason: null }
}

/** The fields a new Step is written with, all empty. An Agent, Task or Merge step needs none. */
const EMPTY_FIELDS = {
  agent: {},
  model: {},
  condition: { value: '', cases: {}, otherwise: [] },
  issue: { comment: '' },
  task: {},
  notify: { message: '' },
  gate: { message: '', answers: [] },
  combine: { join: '' },
  merge: {},
} satisfies Partial<Record<StepKind, Record<string, Value>>>

/** The kinds of Step the editor adds. A Delegate or Join step is only read and shown. */
export type AddableKind = keyof typeof EMPTY_FIELDS

function stepIds(list: StepList): string[] {
  return list.steps.flatMap((step) => [
    step.id,
    ...(step.kind === 'condition' ? step.branches.flatMap(stepIds) : []),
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
