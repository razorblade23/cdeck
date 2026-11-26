import { mediaQuery } from './media'

// Matches while the browser's main pointer is a coarse one, as a finger is, whatever the width of
// the screen. A touchscreen laptop used with its mouse or touchpad doesn't count.
const touchInput = mediaQuery('(pointer: coarse)')

/** Whether to offer the touch features, which is so with touch input at any width. */
export const hasTouchInput = touchInput.matches

/** The same for a component, which is rendered again when the answer changes. */
export const useTouchInput = touchInput.useMatches
