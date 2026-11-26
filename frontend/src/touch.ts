import { useSyncExternalStore } from 'react'

// Matches while the browser's main pointer is a coarse one, as a finger is, whatever the width of
// the screen. A touchscreen laptop used with its mouse or touchpad doesn't count.
const TOUCH_INPUT = window.matchMedia('(pointer: coarse)')

function subscribe(onChange: () => void) {
  TOUCH_INPUT.addEventListener('change', onChange)
  return () => TOUCH_INPUT.removeEventListener('change', onChange)
}

/** Whether to offer the touch features, which is so with touch input at any width. */
export const hasTouchInput = () => TOUCH_INPUT.matches

/** The same for a component, which is rendered again when the answer changes. */
export const useTouchInput = () => useSyncExternalStore(subscribe, hasTouchInput)
