import type { StepList, TreeStep } from './stepTree'

/** Step id -> the ids of the Steps that read it, as the workflow check gave them. */
export type UsedBy = Readonly<Record<string, string[]>>

function find(list: StepList, id: string): TreeStep | null {
  for (const step of list.steps) {
    if (step.id === id) return step
    for (const branch of step.kind === 'condition' ? step.branches : []) {
      const found = find(branch, id)
      if (found) return found
    }
  }
  return null
}

/** The Steps of the tree that read the Step `id`, in the check's order. */
export function stepsUsing(tree: StepList, usedBy: UsedBy, id: string): TreeStep[] {
  return (usedBy[id] ?? []).flatMap((reader) => find(tree, reader) ?? [])
}

/**
 * What to show after a check answered, as with the sentences: any answer replaces it, a problem
 * included, but one that did not answer, or found text that does not parse (nothing described),
 * leaves the last standing.
 */
export function lastUsedBy(
  previous: UsedBy,
  answer: { error: string | null; used_by: UsedBy } | undefined,
): UsedBy {
  if (!answer) return previous
  if (answer.error !== null && Object.keys(answer.used_by).length === 0) return previous
  return answer.used_by
}
