import { mediaQuery } from './media'

/** The widest window, in px, that gets the phone layout: above any phone held upright. */
const NARROW_MAX_WIDTH = 600

const narrowScreen = mediaQuery(`(max-width: ${NARROW_MAX_WIDTH}px)`)

/** Calls `onChange` whenever the window changes between narrow and wide. */
export const subscribeNarrowScreen = narrowScreen.subscribe

export const isNarrowScreen = narrowScreen.matches

/**
 * Whether the window is narrow enough for the phone layout. Only its width counts, not what kind
 * of device or input it has.
 */
export const useNarrowScreen = narrowScreen.useMatches
