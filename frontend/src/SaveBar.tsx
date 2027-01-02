import type { ReactNode, Ref } from 'react'

/** What a save bar says of the changes, in the same words on every page that has one. */
const WORDS = { unsaved: 'Unsaved changes', saved: 'Saved' }

export type SaveBarWords = keyof typeof WORDS

/**
 * The Save of a whole page, kept in reach at the foot of the window while the page scrolls: what
 * the last save came to, if it needs saying, then the button, whether there are unsaved changes,
 * and anything else at the far end. The last child of what it saves.
 */
export function SaveBar({
  ref,
  message,
  words,
  children,
  end,
}: {
  /** To give the bar the focus where its button can't have it. */
  ref?: Ref<HTMLDivElement>
  /** Why the last save was refused, or what it left to say: above the buttons. */
  message?: ReactNode
  words: SaveBarWords | null
  /** The Save button. */
  children: ReactNode
  /** A button at the far end, as Cancel. */
  end?: ReactNode
}) {
  return (
    <div
      ref={ref}
      className="save-bar"
      data-words={words ?? undefined}
      role="group"
      aria-label="Save"
      tabIndex={-1}
    >
      {message && <div className="save-bar-message">{message}</div>}
      {children}
      <span className="muted" role="status">
        {words && WORDS[words]}
      </span>
      {end}
    </div>
  )
}
