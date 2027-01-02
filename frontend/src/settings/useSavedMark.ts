import { createContext, use } from 'react'
import { NO_MARK, type Control, type SavedMark } from './savedMark'

export type Marking = {
  /** Starts a change: what it gives back is to be called with its control once it is saved. */
  begin: () => (at: Control) => void
  clear: () => void
}

export const MarkContext = createContext<SavedMark>(NO_MARK)
export const MarkingContext = createContext<Marking>({ begin: () => () => {}, clear: () => {} })

/** To start a change whose control isn't known until it is saved, as a Backend's. */
export const useMarking = () => use(MarkingContext)

/** One control's part in the page's mark. */
export function useSavedMark(control: Control) {
  const { begin, clear } = useMarking()
  return {
    /** The mark stands here. */
    saved: use(MarkContext).at?.id === control.id,
    /** Call as a change starts, and what it gives back once it is saved. */
    begin: () => {
      const saved = begin()
      return () => saved(control)
    },
    clear,
  }
}
