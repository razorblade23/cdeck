/**
 * Where in the Step tree and in the editor's panel the file's error is to be shown. The server
 * says what the error is about as it finds it; its message is never read for that.
 */
import type { components } from '../api/schema'
// The `.ts` extension lets node's test runner load this file.
import { LIMITS } from './agentStep.ts'
import type { Branch, Path, StepKind, StepList, TreeStep } from './stepTree'

export type ErrorLocation = components['schemas']['ErrorLocationRead']

export type PlacedError = {
  message: string
  /** The Step whose card shows the error, or null where it is shown at the top. */
  step: TreeStep | null
  /**
   * The field, from that Step or else from the top of the file; empty for the whole of it. Under
   * `cases`, a case is its place among them and not its key, unlike in a `Path`.
   */
  field: (string | number)[]
}

export function placeError(
  tree: StepList,
  message: string,
  location: ErrorLocation | null | undefined,
): PlacedError {
  const step = location?.step ? stepAtLocation(tree, location.step) : null
  return { message, step, field: location?.field ?? [] }
}

/** The Step at a location's `step`: indexes of Steps with the branches between them. */
function stepAtLocation(
  list: StepList,
  [index, branch, ...rest]: (number | string)[],
): TreeStep | null {
  const step = typeof index === 'number' ? list.steps[index] : undefined
  if (!step || branch === undefined) return step ?? null
  if (step.kind !== 'condition') return null
  // The cases are numbered as they stand in the file, which the tree keeps, `otherwise` last.
  const inside =
    branch === 'otherwise'
      ? step.branches.find((b) => b.otherwise)
      : step.branches.filter((b) => !b.otherwise)[branch as number]
  return inside ? stepAtLocation(inside, rest) : null
}

/** Whether the Step is in the branch, however deep. */
export function branchHolds(branch: Branch, step: TreeStep): boolean {
  return branch.steps.some(
    (inside) =>
      inside === step ||
      (inside.kind === 'condition' && inside.branches.some((b) => branchHolds(b, step))),
  )
}

/** The fields of each kind of Step that the editor's panel has: a new one is added here. */
const PANEL_FIELDS: Partial<Record<StepKind, string[]>> = {
  agent: [
    'skill',
    'prompt',
    'changes_files',
    'grants',
    'output',
    'limits',
    'model',
    'fails_on',
    'ask',
  ],
  notify: ['message'],
  gate: ['message', 'answers'],
  issue: ['add', 'remove', 'comment'],
}

/** How much of an error's field names a field of the panel, where some are inside others. */
function slotLength([key, second, third]: (string | number)[]): number {
  switch (key) {
    case 'limits':
      return LIMITS.some((limit) => limit === second) ? 2 : 1
    case 'fails_on':
      return second === undefined ? 1 : 2
    case 'output':
      return second === 'properties' && third !== undefined ? 3 : 1
    case 'ask':
      if (second === 'questions') return 2
      return second === 'when' && third !== undefined ? 3 : 1
    default:
      return 1
  }
}

/** The one field of a panel that shows an error, and what of the field it is about. */
export type PanelSlot = {
  path: Path
  /** The place or key inside the field, such as of an item in a list, or null for all of it. */
  item: string | number | null
}

/** Where in the Step's panel the error is shown, or null where it is at the panel's top. */
export function panelSlot({ step, field }: PlacedError): PanelSlot | null {
  if (!step || !PANEL_FIELDS[step.kind]?.includes(String(field[0]))) return null
  const length = slotLength(field)
  return { path: [...step.path, ...field.slice(0, length)], item: field[length] ?? null }
}

/** What the error says of the field at `path` in the file, or null where it is shown elsewhere. */
export function errorAt(placed: PlacedError | null, path: Path): Pick<PanelSlot, 'item'> | null {
  const slot = placed && panelSlot(placed)
  if (!slot || slot.path.length !== path.length) return null
  return slot.path.every((part, i) => part === path[i]) ? { item: slot.item } : null
}
