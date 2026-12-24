/**
 * What a Merge step has: its `resolve:`, which lets an Agent resolve a Conflict with the default
 * branch, and its `fix_checks:`, which lets one fix the checks that failed, each for up to `rounds`
 * rounds. Their Agent, model, limits and grants are written as a Combine step's `resolve:` has them.
 */
// The `.ts` extension lets node's test runner load this file.
import { type BlockKey, type Resolve, readResolve, setResolve, setResolveAgent } from './combineStep.ts'
import type { Path } from './stepTree.ts'
import type { Edit } from './yamlEdit.ts'
import { mapping, parseCore } from './yamlValues.ts'

/** The rounds an Agent may have in either block, and how many where none are set. */
export const ROUNDS = [1, 2, 3]
export const DEFAULT_ROUNDS = 2

export type MergeBlock = Resolve & { rounds: number }

/** Where the `fix_checks:` of the Merge step at `path` stands. */
export const fixChecksPath = (path: Path): Path => [...path, 'fix_checks']

/** The block `key` of the Merge step at `path`, or null where it has none. */
function readBlock(text: string, path: Path, key: BlockKey): MergeBlock | null {
  const block = readResolve(text, path, key)
  if (!block) return null
  const file = mapping(parseCore(text).toJS({ maxAliasCount: -1 }))
  let node: unknown = file
  for (const at of [...path, key]) {
    node = (node as Record<string, unknown> | null | undefined)?.[String(at)]
  }
  const rounds = mapping(node).rounds
  return { ...block, rounds: typeof rounds === 'number' ? rounds : DEFAULT_ROUNDS }
}

export const readFixChecks = (text: string, path: Path): MergeBlock | null =>
  readBlock(text, path, 'fix_checks')

/**
 * The `resolve:` of the Merge step at `path`. It is turned on and off, and its Agent named, as a
 * Combine step's is.
 */
export const readMergeResolve = (text: string, path: Path): MergeBlock | null =>
  readBlock(text, path, 'resolve')

/** Let an Agent fix failed checks, with no settings yet, or take `fix_checks:` out with all it has. */
export const setFixChecks = (path: Path, on: boolean): Edit => setResolve(path, on, 'fix_checks')

/** Name the Agent that fixes failed checks; the empty name leaves it to the file. */
export const setFixChecksAgent = (path: Path, agent: string): Edit =>
  setResolveAgent(path, agent, 'fix_checks')

/** Set a block's rounds; the default, 2, is taken out, so that `{}` is left once none else is set. */
export const setRounds = (path: Path, rounds: number, key: BlockKey = 'fix_checks'): Edit => {
  const at = [...path, key, 'rounds']
  return rounds === DEFAULT_ROUNDS ? { op: 'remove', path: at } : { op: 'set', path: at, value: rounds }
}
