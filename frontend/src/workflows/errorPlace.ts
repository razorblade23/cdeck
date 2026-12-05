/**
 * Where in the Step tree the file's error is to be shown. The server says what the error is
 * about as it finds it; its message is never read for that.
 */
import type { components } from '../api/schema'
import type { Branch, StepList, TreeStep } from './stepTree'

export type ErrorLocation = components['schemas']['ErrorLocationRead']

export type PlacedError = {
  message: string
  /** The Step whose card shows the error, or null where it is shown at the top. */
  step: TreeStep | null
  /** The field, from that Step or else from the top of the file; empty for the whole of it. */
  field: (string | number)[]
}

export function placeError(
  tree: StepList,
  message: string,
  location: ErrorLocation | null | undefined,
): PlacedError {
  const step = location?.step ? stepAt(tree, location.step) : null
  return { message, step, field: location?.field ?? [] }
}

/** The Step at a location's `step`: indexes of Steps with the branches between them. */
function stepAt(list: StepList, [index, branch, ...rest]: (number | string)[]): TreeStep | null {
  const step = typeof index === 'number' ? list.steps[index] : undefined
  if (!step || branch === undefined) return step ?? null
  if (step.kind !== 'condition') return null
  // The cases are numbered as they stand in the file, which the tree keeps, `otherwise` last.
  const inside =
    branch === 'otherwise'
      ? step.branches.find((b) => b.otherwise)
      : step.branches.filter((b) => !b.otherwise)[branch as number]
  return inside ? stepAt(inside, rest) : null
}

/** Whether the Step is in the branch, however deep. */
export function branchHolds(branch: Branch, step: TreeStep): boolean {
  return branch.steps.some(
    (inside) =>
      inside === step ||
      (inside.kind === 'condition' && inside.branches.some((b) => branchHolds(b, step))),
  )
}
