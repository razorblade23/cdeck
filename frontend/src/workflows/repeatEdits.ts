/**
 * A Repeat step (ADR-0063) in the editor: what its body may hold, what its `until` may name, and
 * the edits that change `max` and `until`. It exists only in a version 2 file.
 */
// The `.ts` extension lets node's test runner load this file.
import { guardFields } from './guardEdits.ts'
import { type AddableKind } from './stepOps.ts'
import { branchesOf, type Path, type StepKind, type TreeStep } from './stepTree.ts'
import type { Edit } from './yamlEdit.ts'

/** The kinds of Step a Repeat's body may hold, its Conditions' branches included. */
export const BODY_KINDS: readonly StepKind[] = ['agent', 'model', 'condition', 'gate', 'notify']

/** How many Passes a Repeat may be given. */
export const MAX_PASSES = [1, 2, 3] as const

type Repeat = Extract<TreeStep, { kind: 'repeat' }>

/**
 * The kinds Add Step offers in a list: all of them, less the Repeat where the file is not version
 * 2 or the list is inside a Repeat, and in a Repeat's body only those the body allows.
 */
export function addableKinds(
  all: readonly AddableKind[],
  where: { version2: boolean; inRepeat: boolean },
): AddableKind[] {
  if (where.inRepeat) return all.filter((kind) => BODY_KINDS.includes(kind))
  return where.version2 ? [...all] : all.filter((kind) => kind !== 'repeat')
}

/** Whether a Step, and every Step in its branches, may stand in a Repeat's body. */
export const fitsInBody = (step: TreeStep): boolean =>
  BODY_KINDS.includes(step.kind) && branchesOf(step).every((b) => b.steps.every(fitsInBody))

/** A field of a body Step's output that `until` may name, as `step.field`, with its values. */
export type UntilField = { name: string; values: string[] }

/**
 * What `until` may name: a field with an `enum` of an Agent or Model step's output, or a Gate's
 * answer, of a Step directly in the body (not one inside a Condition of it).
 */
export function untilFields(text: string, repeat: Repeat): UntilField[] {
  return repeat.branches[0].steps
    .filter((step) => step.kind === 'agent' || step.kind === 'model' || step.kind === 'gate')
    // A Run goes on past a failed description step, so `until` may not name its fields.
    .filter((step) => !step.fields.some((field) => field.key === 'pull_request'))
    .flatMap((step) =>
      guardFields(text, step).map((field) => ({ name: `${step.id}.${field.name}`, values: field.values })),
    )
}

export const setMax = (repeat: Path, max: number): Edit => ({
  op: 'set',
  path: [...repeat, 'max'],
  value: max,
})

/** Have the Repeat end on another field, which ends it on its first value. */
export const setUntilField = (repeat: Path, field: UntilField): Edit => ({
  op: 'set',
  path: [...repeat, 'until'],
  value: { value: field.name, in: field.values.slice(0, 1) },
})

export const untilInPath = (repeat: Path): Path => [...repeat, 'until', 'in']
