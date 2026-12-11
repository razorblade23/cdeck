/**
 * What a Model step has that an Agent step doesn't: the Backend it runs on.
 */
// The `.ts` extension lets node's test runner load this file.
import { setText } from './fieldEdits.ts'
import type { Edit, Path } from './yamlEdit.ts'
import { mapping, parseCore, textOr } from './yamlValues.ts'

/** The Backend the Step at `path` names, or null where it runs on Claude. */
export function readBackend(text: string, path: Path): string | null {
  const file = parseCore(text).toJS({ maxAliasCount: -1 })
  const step = path.reduce<unknown>(
    (node, key) => (node as Record<string, unknown> | null | undefined)?.[String(key)],
    file,
  )
  return textOr(mapping(step).backend)
}

/** Name a Backend, or with an empty `name` leave it to Claude. */
export const setBackend = (path: Path, name: string): Edit =>
  setText([...path, 'backend'], name, true)

export type BackendChoice = { value: string; label: string }

/** What the picker offers: Claude, the Backends set in Settings, and the one the file names. */
export function backendChoices(set: string[], named: string | null): BackendChoice[] {
  return [
    { value: '', label: 'Claude' },
    ...set.map((name) => ({ value: name, label: name })),
    ...(named && !set.includes(named)
      ? [{ value: named, label: `${named} (not set in Settings)` }]
      : []),
  ]
}
