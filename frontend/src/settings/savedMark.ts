/**
 * The one mark of the Settings page that says what was saved last. Starting a change takes it
 * away, and only the change started last may bring it back, at its own control. It has no timer.
 */

/** A control of the page: `id` tells it from the others, and `name` is what the page calls it. */
export type Control = { id: string; name: string }

export type SavedMark = {
  /** How many changes have been started: the last one's number. */
  started: number
  /** Where the mark stands, if it does. */
  at: Control | null
}

export const NO_MARK: SavedMark = { started: 0, at: null }

/** A change is started: the mark goes. Its number is the new `started`. */
export const changeStarted = (mark: SavedMark): SavedMark => ({
  started: mark.started + 1,
  at: null,
})

/** The change of this number was saved. One that another has followed shows nothing. */
export const changeSaved = (mark: SavedMark, change: number, at: Control): SavedMark =>
  change === mark.started ? { ...mark, at } : mark

/** Something is being typed, which is not a change yet: one under way may still say it saved. */
export const markCleared = (mark: SavedMark): SavedMark => (mark.at ? { ...mark, at: null } : mark)

/** What the page tells assistive technology, as the mark itself is hidden from it. */
export const markSentence = ({ at }: SavedMark): string => (at ? `Saved: ${at.name}` : '')
