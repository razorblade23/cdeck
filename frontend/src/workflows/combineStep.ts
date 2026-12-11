/**
 * What a Combine step has: the Join it names, which must come before it on every path.
 */
// The `.ts` extension lets node's test runner load this file.
import { setText } from './fieldEdits.ts'
import { samePath, type Path, type StepList, type TreeStep } from './stepTree.ts'
import type { Edit } from './yamlEdit.ts'

/** The ids of the Steps certain to have run before the Step at `target`, or null if not in `list`. */
function certainBefore(list: StepList, target: Path): TreeStep[] | null {
  const known: TreeStep[] = []
  for (const step of list.steps) {
    if (samePath(step.path, target)) return known
    if (step.kind === 'condition') {
      for (const branch of step.branches) {
        const found = certainBefore(branch, target)
        // Nothing in the branches of a Condition is certain after it.
        if (found) return [...known, step, ...found]
      }
    }
    known.push(step)
  }
  return null
}

/** The ids of the Join steps that come before the Step at `path` on every path. */
export const joinChoices = (tree: StepList, path: Path): string[] =>
  (certainBefore(tree, path) ?? []).filter((step) => step.kind === 'join').map((step) => step.id)

/** Name the Join of the Combine step at `path`. */
export const setJoin = (path: Path, id: string): Edit => setText([...path, 'join'], id, false)
