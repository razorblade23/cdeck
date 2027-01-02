import { useMemo, useRef, useState, type ReactNode } from 'react'
import { Icon } from '../icons'
import { changeSaved, changeStarted, markCleared, markSentence, NO_MARK, type SavedMark } from './savedMark'
import { MarkContext, MarkingContext, type Marking } from './useSavedMark'

/** Holds the page's one "Saved", and says it to assistive technology. */
export function SavedMarkArea({ children }: { children: ReactNode }) {
  const [mark, setMark] = useState(NO_MARK)
  const latest = useRef(mark)
  const marking = useMemo<Marking>(() => {
    const set = (next: SavedMark) => {
      latest.current = next
      setMark(next)
    }
    return {
      begin() {
        set(changeStarted(latest.current))
        const change = latest.current.started
        return (at) => set(changeSaved(latest.current, change, at))
      },
      clear: () => set(markCleared(latest.current)),
    }
  }, [])
  return (
    <MarkingContext value={marking}>
      <MarkContext value={mark}>{children}</MarkContext>
      <p className="sr-only" role="status">
        {markSentence(mark)}
      </p>
    </MarkingContext>
  )
}

/**
 * "Saved" beside a control, or "Unsaved changes" where it is typed and not sent yet. Hidden from
 * assistive technology, so that it is no part of the control's name; it takes its room even while
 * it is away, so that nothing moves.
 */
export function Mark({ id, saved, unsaved = false }: { id?: string; saved: boolean; unsaved?: boolean }) {
  return (
    <span
      id={id}
      className="saved-mark"
      data-state={unsaved ? 'unsaved' : saved ? 'saved' : 'away'}
      aria-hidden="true"
    >
      {unsaved ? (
        'Unsaved changes'
      ) : (
        <>
          <Icon name="check" />
          Saved
        </>
      )}
    </span>
  )
}
