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

/**
 * Put `value` in the list at `path`, which holds `values`, or take every one of it from there.
 * Where nothing else is in the list, `emptied` is the edit made instead, if given.
 */
export function chooseItem(
  path: Path,
  values: string[],
  value: string,
  chosen: boolean,
  emptied?: Edit,
): Edit[] {
  if (chosen) return values.includes(value) ? [] : [{ op: 'insert', path, value }]
  if (!values.includes(value)) return []
  if (emptied && values.every((other) => other === value)) return [emptied]
  // From the last, so that the places of those still to go stay.
  return values
    .flatMap((other, index): Edit[] =>
      other === value ? [{ op: 'remove', path: [...path, index] }] : [],
    )
    .reverse()
}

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

/** Where a name stands while it is typed: as `Typing`, with the name it had and has now. */
export type Naming = Typing & { from: string; name: string }

/**
 * What a keystroke in the field of the name of something, now `name`, makes of `text`: the name is
 * written as it stands, so that none is lost by closing the field. Each keystroke renames from what
 * was there before you began, so that a name that passes through another's takes nothing from it.
 * Where it can't be written, the file keeps the name it had. `rename` gives the edits, or why the
 * name won't do.
 */
export function typedName(
  held: Naming | null,
  text: string,
  name: string,
  draft: string,
  rename: (before: string, from: string, to: string) => Edit[] | string,
): Naming {
  const { before, from } = held?.made === text ? held : { before: text, from: name }
  const edits = draft === from ? [] : rename(before, from, draft)
  const result =
    typeof edits === 'string' ? { text: null, reason: edits } : editYaml(before, ...edits)
  return result.reason === null
    ? { before, from, made: result.text, name: draft, reason: null }
    : { before, from, made: before, name: from, reason: result.reason }
}
