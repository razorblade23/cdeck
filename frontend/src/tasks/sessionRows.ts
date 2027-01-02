/** The rows of the live Sessions list, by Task id in their order, and those new since the last. */
export type Rows = { ids: number[]; added: number[] }

/**
 * The rows now that the list holds `ids`, after `before`, which is null until the list has first
 * been read: none of the rows it then has is new. The same object while nothing has changed.
 */
export function nextRows(before: Rows | null, ids: number[]): Rows {
  if (!before) return { ids, added: [] }
  const same = ids.length === before.ids.length && ids.every((id, i) => id === before.ids[i])
  return same ? before : { ids, added: ids.filter((id) => !before.ids.includes(id)) }
}

/**
 * The row to focus once the row `left` has gone with the focus: of the rows still there, the next
 * one after it in `before`, else the one before it. Null if none is left.
 */
export function rowToFocus(before: number[], left: number, now: number[]): number | null {
  const at = before.indexOf(left)
  const there = (id: number) => now.includes(id)
  return before.slice(at + 1).find(there) ?? before.slice(0, Math.max(at, 0)).findLast(there) ?? null
}
