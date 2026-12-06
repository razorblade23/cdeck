/**
 * The `{{ }}` references a Step's prompt, message or comment may hold, as cdeck's own check of the
 * file allows them.
 */

// The `.ts` extension lets node's test runner load this file.
import { readableValues } from './readableValues.ts'
import type { Path } from './stepTree'

/** What a reference to a value of a Step must be, as in `backend/src/cdeck/workflows/files.py`. */
const STEP_REFERENCE = /^[A-Za-z][A-Za-z0-9_-]*\.[A-Za-z_][A-Za-z0-9_]*$/

/** Whether the text at `path` may hold references: a Step's prompt, message or comment. */
export const holdsReferences = (path: Path) =>
  path[0] === 'steps' && ['prompt', 'message', 'comment'].includes(String(path.at(-1)))

/** The references there are for the Step at `path`. */
export function offeredReferences(text: string, path: Path): string[] {
  const made = readableValues(text, path)
    .map(({ step, field }) => `${step}.${field}`)
    .filter((reference) => STEP_REFERENCE.test(reference))
  return ['issue', 'task.title', ...made]
}

/**
 * The reference being typed at `caret`: where its `{{` stands, and what of its name is written so
 * far. Null where none is being typed.
 */
export function referenceAt(value: string, caret: number): { start: number; query: string } | null {
  const open = /\{\{[ \t]*([A-Za-z0-9_.-]*)$/.exec(value.slice(0, caret))
  return open && { start: open.index, query: open[1] }
}

/** Write `reference` whole in place of the one being typed, and say where the caret then belongs. */
export function insertReference(value: string, caret: number, reference: string) {
  const typed = referenceAt(value, caret)
  if (!typed) return { value, caret }
  // What follows goes only where it is the rest of a reference that is already closed.
  const rest = /^[A-Za-z0-9_.-]*[ \t]*\}\}/.exec(value.slice(caret))?.[0] ?? ''
  const before = `${value.slice(0, typed.start)}{{ ${reference} }}`
  return { value: before + value.slice(caret + rest.length), caret: before.length }
}
