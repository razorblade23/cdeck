/** The edits that the fields of the editor's panel make. */

// The `.ts` extension lets node's test runner load this file.
import { type Edit, editYaml, type Path } from './yamlEdit.ts'

/** Write a field. An `optional` one that is emptied is taken out of the file. */
export const setText = (path: Path, value: string, optional: boolean): Edit =>
  value === '' && optional ? { op: 'remove', path } : { op: 'set', path, value }

/** Add an empty item, to be filled in, to the list at `path`. */
export const addItem = (path: Path): Edit => ({ op: 'insert', path, value: '' })

/** Take an item from a list or mapping of `count`. An `optional` one goes with its last item. */
export const removeItem = (
  path: Path,
  index: number | string,
  count: number,
  optional: boolean,
): Edit => ({
  op: 'remove',
  path: count === 1 && optional ? path : [...path, index],
})

/** Where a field stands while it is typed in: the text before, and what has been made of it. */
export type Typing = { before: string; made: string; reason: string | null }

/**
 * What a keystroke in a field makes of `text`. While nothing else changes the text, each is made
 * to the text as it was before you began: a field emptied and typed again keeps its place and
 * quoting, and one typed back to what it was leaves the file untouched.
 */
export function typed(held: Typing | null, text: string, edit: Edit): Typing {
  const before = held?.made === text ? held.before : text
  const result = editYaml(before, edit)
  return result.reason === null
    ? { before, made: result.text, reason: null }
    : { before, made: text, reason: result.reason }
}
