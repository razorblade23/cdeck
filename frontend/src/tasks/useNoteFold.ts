import { useId, useLayoutEffect, useReducer, useRef, useState } from 'react'

type Control = 'toggle' | 'edit' | 'mark'

/**
 * Whether a Note of the timeline is folded, which only a Superseded one can be, and where the focus
 * goes once the control that had it has gone.
 */
export function useNoteFold({
  superseded,
  whole,
  writing,
}: {
  superseded: boolean
  /** All of the timeline shows, so a Note is folded only if you fold it. */
  whole: boolean
  /** A form of the Note is open, which holds it open. */
  writing: boolean
}) {
  // Whether you folded or opened a Superseded Note; until then it is folded, unless all shows.
  const [unfolded, setUnfolded] = useState<boolean | null>(null)
  const folded = superseded && !(unfolded ?? whole)
  const open = !folded || writing
  // The body of a folded Note is made when first opened, and then kept.
  const [shown, setShown] = useState(open)
  if (open && !shown) setShown(true)
  const bodyId = useId()

  // The control to give the focus once it is there.
  const focusNext = useRef<Control | null>(null)
  const [, redraw] = useReducer((times: number) => times + 1, 0)
  const toggle = useRef<HTMLButtonElement>(null)
  const editButton = useRef<HTMLButtonElement>(null)
  const markButton = useRef<HTMLButtonElement>(null)
  useLayoutEffect(() => {
    if (!focusNext.current) return
    const target = { toggle, edit: editButton, mark: markButton }[focusNext.current].current
    if (!target) return // not there yet: the Note as marked is still on its way
    focusNext.current = null
    target.focus()
  })

  return {
    open,
    /** Folded once no form holds it open. */
    folded,
    shown,
    bodyId,
    toggle,
    editButton,
    markButton,
    /** Opens or folds it, as you chose; null leaves it to how it starts. */
    setUnfolded,
    focusOn(control: Control) {
      focusNext.current = control
      redraw()
    },
  }
}
