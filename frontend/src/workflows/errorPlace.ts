/**
 * Where in the Step tree and in the editor's panels the file's error is to be shown. The server
 * says what the error is about as it finds it; its message is never read for that.
 */
import type { components } from '../api/schema'
// The `.ts` extension lets node's test runner load this file.
import { AGENT_LIMITS, ASSESS_FIELDS, LIMITS, SUGGEST_FIELDS } from './agentStep.ts'
import { type Branch, branchesOf, type Path, type StepKind, type StepList, type TreeStep } from './stepTree.ts'

export type ErrorLocation = components['schemas']['ErrorLocationRead']

export type PlacedError = {
  message: string
  /** The Step whose card shows the error, or null where it is shown at the page's top. */
  step: TreeStep | null
  /**
   * The field, from that Step or else from the top of the file; empty for the whole of it. Under
   * `cases`, a case is its place among them and not its key, unlike in a `Path`.
   */
  field: (string | number)[]
}

export function placeError(
  tree: StepList,
  message: string,
  location: ErrorLocation | null | undefined,
): PlacedError {
  const step = location?.step ? stepAtLocation(tree, location.step) : null
  // The field of a Step that isn't found must not pass for one of the file's own.
  const lost = location?.step != null && step === null
  return { message, step, field: lost ? [] : (location?.field ?? []) }
}

/** The Step at a location's `step`: indexes of Steps with the branches between them. */
function stepAtLocation(
  list: StepList,
  [index, branch, ...rest]: (number | string)[],
): TreeStep | null {
  const step = typeof index === 'number' ? list.steps[index] : undefined
  if (!step || branch === undefined) return step ?? null
  if (step.kind === 'repeat') {
    return branch === 'steps' ? stepAtLocation(step.branches[0], rest) : null
  }
  if (step.kind !== 'condition') return null
  // The cases are numbered as they stand in the file, which the tree keeps, `otherwise` last.
  const inside =
    branch === 'otherwise'
      ? step.branches.find((b) => b.otherwise)
      : step.branches.filter((b) => !b.otherwise)[branch as number]
  return inside ? stepAtLocation(inside, rest) : null
}

/** Whether the Step is in the branch, however deep. */
export function branchHolds(branch: Branch, step: TreeStep): boolean {
  return branch.steps.some(
    (inside) =>
      inside === step ||
      branchesOf(inside).some((b) => branchHolds(b, step)),
  )
}

/** The fields of each kind of Step that its panel has: a new one is added here. */
const PANEL_FIELDS: Record<StepKind, string[]> = {
  agent: [
    'skill',
    'prompt',
    'changes_files',
    'grants',
    'output',
    'limits',
    'model',
    'keep_model',
    'notes',
    'thinking',
    'fails_on',
    'ask',
    'assess',
    'pull_request',
  ],
  model: [
    'prompt',
    'output',
    'limits',
    'backend',
    'model',
    'keep_model',
    'notes',
    'fails_on',
    'ask',
    'assess',
  ],
  condition: ['value', 'cases'],
  repeat: ['max', 'until'],
  notify: ['message'],
  gate: ['message', 'answers'],
  issue: ['comment'],
  task: ['add', 'remove', 'note', 'category', 'supersedes'],
  // Shown, not edited, apart from `resolve:`; the rest of its errors are on the card.
  delegate: ['resolve'],
  join: [],
  combine: ['join', 'resolve'],
  merge: ['resolve', 'fix_checks'],
}

/** The same for the panel of settings and Grants, whose fields are from the top of the file. */
const SETTINGS_FIELDS = ['name', 'description', 'projects', 'trigger', 'grants']
const GRANT_FIELDS = ['domains', 'read', 'caches', 'web_tools', 'unix_sockets', 'command_minutes']

/** How much of an error's field names a setting: a Grant and its fields are inside `grants`. */
function settingLength([key, second, third, fourth]: (string | number)[]): number {
  if (key === 'trigger') return second === 'label' || second === 'enabled' ? 2 : 1
  if (key !== 'grants' || second === undefined) return 1
  // Each of `caches` has a field of its own.
  if (third === 'caches' && fourth !== undefined) return 4
  return GRANT_FIELDS.includes(String(third)) ? 3 : 2
}

/** How much of an error's field names a field of the panel, where some are inside others. */
function slotLength([key, second, third]: (string | number)[]): number {
  switch (key) {
    case 'limits':
      return LIMITS.some((limit) => limit === second) ? 2 : 1
    case 'pull_request':
      return second === 'body' ? 2 : 1
    case 'until':
      return second === 'value' || second === 'in' ? 2 : 1
    case 'fails_on':
      return second === undefined ? 1 : 2
    case 'resolve':
    case 'fix_checks':
      if (second === 'limits') return AGENT_LIMITS.some((limit) => limit === third) ? 3 : 2
      if (second === 'verify') {
        return ['rounds', 'minutes', 'model'].includes(String(third)) ? 3 : 2
      }
      return ['grants', 'agent', 'model', 'rounds'].includes(String(second)) ? 2 : 1
    case 'output':
      return second === 'properties' && third !== undefined ? 3 : 1
    case 'ask':
      if (second === 'questions') return 2
      return second === 'when' && third !== undefined ? 3 : 1
    case 'assess':
      if (ASSESS_FIELDS.some((key) => key === second)) return 2
      if (second === 'suggest') return SUGGEST_FIELDS.some((key) => key === third) ? 3 : 1
      return second === 'when' && third !== undefined ? 3 : 1
    default:
      return 1
  }
}

/** The one field of a panel that shows an error, and what of the field it is about. */
export type PanelSlot = {
  path: Path
  /** The place or key inside the field, such as of an item in a list, or null for all of it. */
  item: string | number | null
}

/**
 * Where the error is shown in the panel of its Step, or of the settings and Grants for one about
 * no Step; null where no field there is the one.
 */
export function panelSlot({ step, field }: PlacedError): PanelSlot | null {
  const fields = step ? PANEL_FIELDS[step.kind] : SETTINGS_FIELDS
  if (!fields?.includes(String(field[0]))) return null
  const length = step ? slotLength(field) : settingLength(field)
  const path = [...(step?.path ?? []), ...field.slice(0, length)]
  return { path, item: field[length] ?? null }
}

/** What the error says of the field at `path` in the file, or null where it is shown elsewhere. */
export function errorAt(placed: PlacedError | null, path: Path): Pick<PanelSlot, 'item'> | null {
  const slot = placed && panelSlot(placed)
  if (!slot || slot.path.length !== path.length) return null
  return slot.path.every((part, i) => part === path[i]) ? { item: slot.item } : null
}
