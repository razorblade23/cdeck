/**
 * What a Merge step has: its `fix_checks:`, which lets an Agent fix the checks that failed, for up
 * to `rounds` rounds. Its Agent, model, limits and grants are written as a Combine step's `resolve:`
 * has them.
 */
// The `.ts` extension lets node's test runner load this file.
import { type Resolve, readResolve, setResolve, setResolveAgent } from './combineStep.ts'
import type { Path } from './stepTree.ts'
import type { Edit } from './yamlEdit.ts'
import { mapping, parseCore } from './yamlValues.ts'

/** The rounds an Agent may have to fix failed checks, and how many where none are set. */
export const ROUNDS = [1, 2, 3]
export const DEFAULT_ROUNDS = 2

export type FixChecks = Resolve & { rounds: number }

/** Where the `fix_checks:` of the Merge step at `path` stands. */
export const fixChecksPath = (path: Path): Path => [...path, 'fix_checks']

/** The `fix_checks:` of the Merge step at `path`, or null where it has none. */
export function readFixChecks(text: string, path: Path): FixChecks | null {
  const block = readResolve(text, path, 'fix_checks')
  if (!block) return null
  const file = mapping(parseCore(text).toJS({ maxAliasCount: -1 }))
  let node: unknown = file
  for (const key of fixChecksPath(path)) {
    node = (node as Record<string, unknown> | null | undefined)?.[String(key)]
  }
  const rounds = mapping(node).rounds
  return { ...block, rounds: typeof rounds === 'number' ? rounds : DEFAULT_ROUNDS }
}

/** Let an Agent fix failed checks, with no settings yet, or take `fix_checks:` out with all it has. */
export const setFixChecks = (path: Path, on: boolean): Edit => setResolve(path, on, 'fix_checks')

/** Name the Agent that fixes failed checks; the empty name leaves it to the file. */
export const setFixChecksAgent = (path: Path, agent: string): Edit =>
  setResolveAgent(path, agent, 'fix_checks')

/** Set the rounds; the default, 2, is taken out, so that `{}` is left once none else is set. */
export const setRounds = (path: Path, rounds: number): Edit => {
  const at = [...fixChecksPath(path), 'rounds']
  return rounds === DEFAULT_ROUNDS ? { op: 'remove', path: at } : { op: 'set', path: at, value: rounds }
}
