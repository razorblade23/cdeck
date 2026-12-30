/**
 * Which button of the Blocked view gets the focus back. Pure, so it is tested. An item is known by
 * its Task's id, and its buttons by their texts in order, of which the first is its title.
 */

/** A button of an item, to find again once the item may have been drawn anew. */
export type MapButton = {
  taskId: number
  text: string
  /** Which of the item's buttons with that text: a number can stand in it more than once. */
  nth: number
}

/** The button at `index` of the Task's item. */
export function mapButton(taskId: number, texts: string[], index: number): MapButton {
  const text = texts[index]
  return { taskId, text, nth: texts.slice(0, index).filter((t) => t === text).length }
}

/**
 * Where that button is in its item now, or if it has gone, the item's title. Null without an item.
 */
export function sameButton(texts: string[], was: MapButton): number | null {
  if (texts.length === 0) return null
  const same = texts.flatMap((text, i) => (text === was.text ? [i] : []))
  return same[was.nth] ?? same.at(-1) ?? 0
}

/**
 * What gets the focus when the Task open is closed: the number `pressed` in the map to open one, or
 * the item it was in. If that has gone, or no number was pressed, the item of the Task `closed`, or
 * else of the one `firstOpened`. Null if none of them is on the map.
 */
export function focusOnClose(
  textsOf: (taskId: number) => string[],
  opened: { pressed: MapButton | null; closed: number | null; firstOpened: number | null },
): { taskId: number; index: number } | null {
  const { pressed, closed, firstOpened } = opened
  const index = pressed && sameButton(textsOf(pressed.taskId), pressed)
  if (pressed && index !== null) return { taskId: pressed.taskId, index }
  const taskId = [closed, firstOpened].find((id) => id !== null && textsOf(id).length > 0)
  return taskId == null ? null : { taskId, index: 0 }
}
