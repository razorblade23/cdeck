import {
  PointerSensor,
  TouchSensor,
  pointerWithin,
  useSensor,
  useSensors,
  type CollisionDetection,
  type PointerSensorOptions,
  type TouchSensorOptions,
} from '@dnd-kit/core'
import {
  arrayMove,
  verticalListSortingStrategy,
  type SortingStrategy,
} from '@dnd-kit/sortable'
import type { PointerEvent, TouchEvent } from 'react'

// How far a mouse must move with its button down to pick a Card up, so that a click doesn't.
const MOUSE_DISTANCE_PX = 5
// How long a finger must rest on a Card to pick it up, which is short of the browser's own long
// press (about 500 ms), and how far it may stray meanwhile. Further is a swipe, which scrolls.
const HOLD_MS = 250
const HOLD_TOLERANCE_PX = 8

/** Spread onto whatever on a Card takes presses of its own: no drag starts from inside it. */
export const noDrag = { 'data-no-drag': true }

const mayDrag = (target: EventTarget) => !(target as Element).closest('[data-no-drag]')

/** Picks a Card up as soon as it is dragged, by anything but a finger. */
class DragSensor extends PointerSensor {
  static activators = [
    {
      eventName: 'onPointerDown' as const,
      handler: (event: PointerEvent, options: PointerSensorOptions) =>
        event.nativeEvent.pointerType !== 'touch' &&
        mayDrag(event.target) &&
        PointerSensor.activators[0].handler(event, options),
    },
  ]
}

/** Picks a Card up once a finger has been held on it. */
class HoldSensor extends TouchSensor {
  static activators = [
    {
      eventName: 'onTouchStart' as const,
      handler: (event: TouchEvent, options: TouchSensorOptions) =>
        mayDrag(event.target) && TouchSensor.activators[0].handler(event, options),
    },
  ]
}

/**
 * How a Card is picked up: with a mouse by dragging it, by touch by holding it first. Which of the
 * two applies goes by what presses the Card, not by the device or the width of its screen.
 */
export const useCardSensors = () =>
  useSensors(
    useSensor(DragSensor, { activationConstraint: { distance: MOUSE_DISTANCE_PX } }),
    useSensor(HoldSensor, {
      activationConstraint: { delay: HOLD_MS, tolerance: HOLD_TOLERANCE_PX },
    }),
  )

/** Whether any of a Column's Cards are beside each other, rather than all stacked. */
const sideBySide = (rects: { left: number }[]) => new Set(rects.map((r) => r.left)).size > 1

/**
 * Previews a reorder of Cards that may be laid out side by side, in rows: each moves to the place
 * it would take, at its own size, with every row as tall as the tallest Card then in it. Cards all
 * stacked make room for each other by their heights.
 */
export const cardSortingStrategy: SortingStrategy = (args) => {
  const { rects, activeIndex, overIndex, index } = args
  // Cards not yet measured leave holes, which flat() drops.
  const measured = rects.flat()
  if (!sideBySide(measured)) return verticalListSortingStrategy(args)
  if (measured.length < rects.length) return null
  // The first row is full, so it has all the places across.
  const first = rects.filter((r) => r.top === rects[0].top)
  const gap = rects.length > first.length ? rects[first.length].top - rects[0].bottom : 0
  const reordered = arrayMove(rects, activeIndex, overIndex)
  const place = arrayMove([...rects.keys()], activeIndex, overIndex).indexOf(index)
  let top = rects[0].top
  for (let start = 0; start + first.length <= place; start += first.length) {
    const row = reordered.slice(start, start + first.length)
    top += Math.max(...row.map((r) => r.height)) + gap
  }
  return {
    x: first[place % first.length].left - rects[index].left,
    y: top - rects[index].top,
    scaleX: 1,
    scaleY: 1,
  }
}

/** A Column as a Card can be dropped on it: its own drop target, and those of its Cards in order. */
export type DropColumn = {
  id: string
  cardIds: number[]
  /**
   * A drag past its own Cards lands on the last of them, with `atEnd` in the collision's data, so
   * that the preview shows the dragged Card going to the end. The drop is still one at the end.
   */
  previewsEnd?: boolean
}

/**
 * Picks the drop target by what is under the pointer or finger, so that neither the size of the
 * dragged Card nor where it was grabbed matters: the Card there if any, else the Column there, else
 * nothing. Between a Column's Cards, stacked or side by side in rows, it picks the nearest of them,
 * so that a drop there does not go to the end. In the dragged Card's own Column the same goes for
 * anywhere above the top Card, so that overshooting it does not either. Past the last Card, which
 * is below it or, side by side, after it in its row, is the Column's end: the Column is picked
 * there, unless it previews its end.
 */
export const dropUnderPointer =
  (columns: DropColumn[]): CollisionDetection =>
  (args) => {
    const { active, pointerCoordinates: pointer, droppableRects } = args
    if (!pointer) return []
    const under = pointerWithin(args)
    const column = columns.find((c) => under.some((hit) => hit.id === c.id))
    if (!column) return []
    const card = under.find((hit) => column.cardIds.includes(Number(hit.id)))
    if (card) return [card]
    const cards = column.cardIds.flatMap((id) => {
      const rect = droppableRects.get(id)
      return rect ? [{ id, rect }] : []
    })
    const own = column.cardIds.includes(Number(active.id))
    const last = cards.at(-1)?.rect
    if (!last) return [{ id: column.id }]
    const pastLast =
      pointer.y >= last.bottom ||
      (sideBySide(cards.map((c) => c.rect)) && pointer.y >= last.top && pointer.x >= last.right)
    const takesNearestCard = !pastLast && (own || pointer.y > cards[0].rect.top)
    if (!takesNearestCard) {
      return column.previewsEnd && own
        ? [{ id: cards[cards.length - 1].id, data: { atEnd: true } }]
        : [{ id: column.id }]
    }
    const distance = ({ rect }: (typeof cards)[number]) =>
      Math.hypot(
        Math.max(rect.left - pointer.x, pointer.x - rect.right, 0),
        Math.max(rect.top - pointer.y, pointer.y - rect.bottom, 0),
      )
    const nearest = cards.reduce((a, b) => (distance(b) < distance(a) ? b : a))
    return [{ id: nearest.id }]
  }
