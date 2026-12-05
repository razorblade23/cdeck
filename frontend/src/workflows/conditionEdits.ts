/**
 * What a Condition step reads and its cases: what there is to choose from, and the edits.
 */
import { readableValues } from './readableValues.ts'
import { stepCount } from './stepOps.ts'
import type { Branch, TreeStep } from './stepTree'
import type { Edit, Path } from './yamlEdit'

export type ConditionView = {
  /** The values the Condition may read, each as `step.field`. */
  values: string[]
  /** What its cases may be, or null where it reads none of those. */
  choices: string[] | null
  /** The choices that have no case yet. */
  unused: string[]
}

export function conditionView(
  text: string,
  step: Extract<TreeStep, { kind: 'condition' }>,
): ConditionView {
  const readable = readableValues(text, step.path).flatMap((value) =>
    value.choices ? [{ name: `${value.step}.${value.field}`, choices: value.choices }] : [],
  )
  const choices = readable.find((value) => value.name === step.value)?.choices ?? null
  const cases = new Set(step.branches.filter((b) => !b.otherwise).map((b) => b.name))
  return {
    values: readable.map((value) => value.name),
    choices,
    unused: (choices ?? []).filter((choice) => !cases.has(choice)),
  }
}

export const setValue = (condition: Path, value: string): Edit => ({
  op: 'set',
  path: [...condition, 'value'],
  value,
})

export const addCase = (condition: Path, name: string): Edit => ({
  op: 'set',
  path: [...condition, 'cases', name],
  value: [],
  block: true,
})

export const renameCase = (branch: Branch, to: string): Edit => ({
  op: 'rename',
  path: branch.path,
  to,
})

export const removeCase = (branch: Branch): Edit => ({ op: 'remove', path: branch.path })

/** What to tell before a case with Steps is removed, or null where nothing goes with it. */
export function caseRemovalWarning(branch: Branch): string | null {
  const within = stepCount(branch)
  if (within === 0) return null
  const them = within === 1 ? 'The 1 Step in it goes' : `The ${within} Steps in it go`
  return `Remove the case ${branch.name}? ${them} with it.`
}
