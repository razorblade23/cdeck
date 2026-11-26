import { useSyncExternalStore } from 'react'
import { hasTouchInput, useTouchInput } from '../touch'

// How much shorter than at its tallest, in px, the page must be for a keyboard to be taken to be
// open: more than the browser's own bars take as they come and go, and less than a keyboard.
const KEYBOARD_MIN_HEIGHT = 150

// The tallest the page has been at each width: its height with no keyboard.
const tallest = new Map<number, number>()

/** Whether the page is clearly shorter than the tallest it has been at its present width. */
function isShortened() {
  const width = document.documentElement.clientWidth
  const viewport = window.visualViewport
  // What a keyboard leaves visible, whether or not it resizes the page. Pinch zooming shrinks
  // that too, which `scale` makes up for.
  const height = viewport ? viewport.height * viewport.scale : window.innerHeight
  const most = Math.max(tallest.get(width) ?? 0, height)
  tallest.set(width, most)
  return most - height > KEYBOARD_MIN_HEIGHT
}

// From the start, so that the full height is known by the time a keyboard first opens.
isShortened()
window.addEventListener('resize', isShortened)

const isTerminalFocused = () => document.activeElement?.closest('.xterm') != null

const snapshot = () => isShortened() && isTerminalFocused()

function subscribe(onChange: () => void) {
  const viewport = window.visualViewport
  window.addEventListener('resize', onChange)
  viewport?.addEventListener('resize', onChange)
  document.addEventListener('focusin', onChange)
  document.addEventListener('focusout', onChange)
  return () => {
    window.removeEventListener('resize', onChange)
    viewport?.removeEventListener('resize', onChange)
    document.removeEventListener('focusin', onChange)
    document.removeEventListener('focusout', onChange)
  }
}

/**
 * Whether the on-screen keyboard is open for a Terminal. No browser says so, so this is a guess:
 * with touch input, a Terminal has the focus and the page is clearly shorter than the tallest it
 * has been at the same width. The focus alone would not do, as Android's back button closes the
 * keyboard and leaves the focus.
 */
export const isKeyboardOpen = () => hasTouchInput() && snapshot()

/** The same for a component, which is rendered again when the answer changes. */
export function useKeyboardOpen() {
  const touch = useTouchInput()
  const seemsOpen = useSyncExternalStore(subscribe, snapshot)
  return touch && seemsOpen
}
