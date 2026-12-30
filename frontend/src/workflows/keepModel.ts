/**
 * `keep_model` of an Agent or Model step: a model chosen at Dispatch doesn't reach the Step.
 */
// The `.ts` extension lets node's test runner load this file.
import type { DispatchModel } from '../tasks/modelChoices.ts'
import type { Edit, Path } from './yamlEdit.ts'
import { mapping, parseCore } from './yamlValues.ts'

/** Whether the Step at `path` keeps its own model. */
export function readKeepModel(text: string, path: Path): boolean {
  const file = parseCore(text).toJS({ maxAliasCount: -1 })
  const step = path.reduce<unknown>(
    (node, key) => (node as Record<string, unknown> | null | undefined)?.[String(key)],
    file,
  )
  return mapping(step).keep_model === true
}

/** A Step takes the Dispatch choice unless marked, so only the mark is written. */
export const setKeepModel = (path: Path, keeps: boolean): Edit =>
  keeps
    ? { op: 'set', path: [...path, 'keep_model'], value: true }
    : { op: 'remove', path: [...path, 'keep_model'] }

/** What the Dispatch sheet says of the marked Steps, once a model is chosen; else null. */
export function keptModelsLine(chosen: DispatchModel | null, steps: string[]): string | null {
  if (chosen === null || steps.length === 0) return null
  return `These steps keep their own model: ${steps.join(', ')}.`
}
