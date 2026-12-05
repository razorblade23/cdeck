/**
 * Where in the Step tree and in the editor's panel the file's error is to be shown. The server
 * says what the error is about as it finds it; its message is never read for that.
 */
import type { components } from '../api/schema'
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

/** The fields of each kind of Step that the editor's panel has: a new field is added here. */
const PANEL_FIELDS: Partial<Record<StepKind, string[]>> = {
  notify: ['message'],
  gate: ['message', 'answers'],
  issue: ['add', 'remove', 'comment'],
}

/** Whether a field of the Step's panel shows the error; where none does, the panel's top does. */
export function atAField({ step, field }: PlacedError): boolean {
  return step !== null && (PANEL_FIELDS[step.kind]?.includes(String(field[0])) ?? false)
}

/**
 * What the error says of the field at `path` in the file: what is left of it inside that field,
 * such as the place of an item in a list, or null where it is not about the field.
 */
export function errorWithin(placed: PlacedError | null, path: Path): (string | number)[] | null {
  if (!placed?.step) return null
  const at: Path = [...placed.step.path, ...placed.field]
  if (!path.every((part, i) => part === at[i])) return null
  return at.slice(path.length) as (string | number)[]
}
