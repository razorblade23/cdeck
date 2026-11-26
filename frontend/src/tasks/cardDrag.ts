import {
  PointerSensor,
  TouchSensor,
  useSensor,
  useSensors,
  type PointerSensorOptions,
  type TouchSensorOptions,
} from '@dnd-kit/core'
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
