import type { StepKind, TreeStep, WrittenField } from './stepTree.ts'

/**
 * The fields each kind of Step shows openly on its card, by the key the file writes. Every other
 * field the Step sets goes under More. This is the one place the list is kept.
 */
export const OPEN_FIELDS: Readonly<Record<StepKind, readonly string[]>> = {
  agent: ['when', 'skill', 'changes_files', 'verify', 'guard'],
  model: ['when', 'backend', 'guard'],
  condition: ['value', 'guard'],
  repeat: ['max', 'until', 'last_pass', 'guard'],
  issue: ['comment'],
  task: ['when', 'add', 'remove', 'note', 'category', 'supersedes'],
  notify: ['when', 'message'],
  gate: ['when', 'message', 'answers', 'guard'],
  delegate: ['tasks', 'workflow', 'approved_by', 'resolve'],
  join: ['delegate'],
  combine: ['join', 'resolve'],
  merge: ['reviewed', 'tested'],
}

/** A text over this many characters, or over one line, is cut short on the card. */
const LONGEST = 120

/** A value on one line, cut where it is long or runs over lines. */
export function shortValue(value: string): string {
  const [first, ...rest] = value.trim().split('\n')
  const line = first.slice(0, LONGEST)
  return rest.length > 0 || line.length < first.length ? `${line.trimEnd()}…` : line
}

/** The fields of a Step that the card does not show openly, for More. */
export function moreFields(step: TreeStep): WrittenField[] {
  const open = OPEN_FIELDS[step.kind]
  return step.fields
    .filter((field) => !open.includes(field.key))
    .map((field) => ({
      ...field,
      value: shortValue(field.value),
      ...(field.items && { items: field.items.map(shortValue) }),
      ...(field.pairs && {
        pairs: field.pairs.map((pair) => ({ key: pair.key, value: shortValue(pair.value) })),
      }),
    }))
}
