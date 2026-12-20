/**
 * What a Delegate step has to choose: the Task step whose Child Tasks it runs, the Workflow they
 * carry out, and the Gate whose Answer approves them; and the Delegate step a Join waits for.
 */
// The `.ts` extension lets node's test runner load this file.
import { certainBefore } from './combineStep.ts'
import { setText } from './fieldEdits.ts'
import type { Path, StepKind, StepList } from './stepTree.ts'
import type { Edit } from './yamlEdit.ts'

/** The ids of the steps of `kind` that come before the Step at `path` on every path. */
export function stepsBefore(tree: StepList, path: Path, kind: StepKind): string[] {
  return (certainBefore(tree, path) ?? []).filter((step) => step.kind === kind).map((step) => step.id)
}

/** The fields of a Delegate or Join step that name something, by the key the file writes. */
export type DelegateField = 'tasks' | 'workflow' | 'approved_by' | 'delegate'

/** Name what the Delegate or Join step at `path` has in `field`. */
export const setDelegateField = (path: Path, field: DelegateField, value: string): Edit =>
  setText([...path, field], value, false)

/**
 * What the picker of a field offers: `choices`, and the `named` one too where the file names
 * another, so that it can be seen. `listed` is false for that one.
 */
export function offered(choices: string[], named: string): { value: string; listed: boolean }[] {
  const all = named && !choices.includes(named) ? [...choices, named] : choices
  return all.map((value) => ({ value, listed: choices.includes(value) }))
}
