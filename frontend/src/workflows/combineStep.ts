/**
 * What a Combine step has: the Join it names, which must come before it on every path, and its
 * `resolve:`, which lets an Agent resolve the Conflicts it meets (ADR-0038).
 */
// The `.ts` extension lets node's test runner load this file.
import { AGENT_LIMITS, type AgentLimit, LIMITS, readAgent } from './agentStep.ts'
import { setText } from './fieldEdits.ts'
import { samePath, type Path, type StepList, type TreeStep } from './stepTree.ts'
import type { Edit } from './yamlEdit.ts'
import { isMapping, mapping, parseCore, textOr } from './yamlValues.ts'

/** The ids of the Steps certain to have run before the Step at `target`, or null if not in `list`. */
export function certainBefore(list: StepList, target: Path): TreeStep[] | null {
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

/** The Agents a Workflow file can name, by the key it names them with. */
export const FILE_AGENTS = { 'claude-code': 'Claude Code', codex: 'Codex' }

/** What an Agent with no limit set is held to for each Attempt, by its key. */
const DEFAULT_LIMITS: Record<keyof typeof FILE_AGENTS, string> = {
  'claude-code': '30 minutes and 5 USD',
  codex: '30 minutes and 2,000,000 tokens',
}

const LIMITS_TAKEN: Record<keyof typeof FILE_AGENTS, AgentLimit[]> = {
  'claude-code': [...LIMITS],
  codex: ['minutes', 'tokens'],
}

export type Resolve = {
  grants: string[]
  /** The names of the Grants the file defines. */
  definedGrants: string[]
  /** The limits its Agent takes, and any other the file gives. */
  limits: { limit: AgentLimit; value: string | null }[]
  /** What holds for each Attempt where the file gives no limit. */
  defaultLimits: string
  /** The Agent the block names, or null where it is the file's. */
  agent: string | null
  /** What the Agent is called where the block names none. */
  fileAgent: string
  model: string | null
}

/** Where the `resolve:` of the Combine step at `path` stands. */
export const resolvePath = (path: Path): Path => [...path, 'resolve']

/** Where an Agent block of the step at `path` stands: its `resolve:` or its `fix_checks:`. */
export type BlockKey = 'resolve' | 'fix_checks'

/**
 * The `resolve:` of the Combine step at `path`, or null where it has none. One that is written but
 * is no mapping, such as an empty one, is none: the file is invalid until it is put right.
 */
export function readResolve(text: string, path: Path, key: BlockKey = 'resolve'): Resolve | null {
  const at = [...path, key]
  const file = mapping(parseCore(text).toJS({ maxAliasCount: -1 }))
  const block = at.reduce<unknown>(
    (node, key) => (node as Record<string, unknown> | null | undefined)?.[String(key)],
    file,
  )
  if (!isMapping(block)) return null
  // Its settings are written as an Agent step's are.
  const { grants, definedGrants, model } = readAgent(text, at)
  const agent = textOr(block.agent)
  const byFile = textOr(file.agent) ?? 'claude-code'
  const named = agent ?? byFile
  const known = named === 'codex' ? named : 'claude-code'
  const given = mapping(block.limits)
  return {
    grants,
    definedGrants,
    limits: AGENT_LIMITS.filter(
      (limit) => LIMITS_TAKEN[known].includes(limit) || limit in given,
    ).map((limit) => ({ limit, value: textOr(given[limit]) })),
    defaultLimits: DEFAULT_LIMITS[known],
    agent,
    fileAgent: Object.entries(FILE_AGENTS).find(([key]) => key === byFile)?.[1] ?? byFile,
    model,
  }
}

/** Let an Agent resolve Conflicts, with no settings yet, or take `resolve:` out with all it has. */
export const setResolve = (path: Path, on: boolean, key: BlockKey = 'resolve'): Edit =>
  on ? { op: 'set', path: [...path, key], value: {} } : { op: 'remove', path: [...path, key] }

/** Name the Agent that resolves Conflicts; the empty name leaves it to the file. */
export const setResolveAgent = (path: Path, agent: string, key: BlockKey = 'resolve'): Edit =>
  setText([...path, key, 'agent'], agent, true)
