/**
 * The `{{ }}` references a Step's prompt, message or comment may hold, as cdeck's own check of the
 * file allows them.
 */

// The `.ts` extension lets node's test runner load this file.
import { readableValues } from './readableValues.ts'
import type { Path } from './stepTree'
import { parseCore } from './yamlValues.ts'

/** What a reference to a value of a Step must be, as in `backend/src/cdeck/workflows/files.py`. */
const STEP_REFERENCE = /^[A-Za-z][A-Za-z0-9_-]*\.[A-Za-z_][A-Za-z0-9_]*$/

/** The local context a Step's text may name, which cdeck fills in (ADR-0032, ADR-0043). */
const CONTEXT_REFERENCES = [
  'open_issues',
  'files',
  'commits',
  'glossary',
  'kinds',
  'areas',
  'history',
  'parallel_work',
  'open_tasks',
  'your_words',
  'tasks_folder',
  'blocked_by',
]

/** Those that only the prompt of an Agent step may hold (ADR-0089). */
const AGENT_PROMPT_REFERENCES = ['tasks_folder', 'blocked_by']

/** Whether the text at `path` may hold references: a Step's prompt, message or comment. */
export const holdsReferences = (path: Path) =>
  path[0] === 'steps' && ['prompt', 'message', 'comment'].includes(String(path.at(-1)))

/** The `type` of the Step at `path`, or undefined where the text can't be read. */
function stepType(text: string, path: Path): unknown {
  try {
    return parseCore(text).getIn([...path, 'type'])
  } catch {
    return undefined
  }
}

/** The references there are for the Step at `path`. */
export function offeredReferences(text: string, path: Path): string[] {
  const made = readableValues(text, path)
    .map(({ step, field }) => `${step}.${field}`)
    .filter((reference) => STEP_REFERENCE.test(reference))
  return ['task', 'issue', 'task.title', ...CONTEXT_REFERENCES, ...made]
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

// The list of references to choose from is open where there are offers for the caret it is held
// for, which is null while none is. Only typing opens it.

/** The caret to hold after a keystroke. */
export const caretAfterTyping = (readOnly: boolean, caret: number) => (readOnly ? null : caret)

/** The caret to hold after the selection moves, which may close the list but never opens it. */
export const caretAfterSelecting = (was: number | null, start: number, end: number) =>
  was === null || start !== end ? null : start

/** What to offer at `caret` of `value`, which is what is written at `path`. */
export function offersAt(text: string, path: Path, value: string, caret: number | null): string[] {
  const typed = caret === null || !holdsReferences(path) ? null : referenceAt(value, caret)
  if (!typed) return []
  const agentPrompt = path.at(-1) === 'prompt' && stepType(text, path.slice(0, -1)) === 'agent'
  return offeredReferences(text, path.slice(0, -1)).filter(
    (reference) =>
      // Only a prompt may hold `{{ your_words }}`.
      (reference !== 'your_words' || path.at(-1) === 'prompt') &&
      (agentPrompt || !AGENT_PROMPT_REFERENCES.includes(reference)) &&
      reference.toLowerCase().includes(typed.query.toLowerCase()),
  )
}

/** Whether a key closes the list, rather than whatever it would close otherwise. */
export const closesOffers = (key: string, open: boolean) => open && key === 'Escape'
