import { useCallback, useLayoutEffect, useRef, useState } from 'react'
import { withCtrl } from './keys'

/**
 * A Ctrl that is tapped before the character it goes with. While it is armed, `applyTo`, given
 * what is typed, applies it to the next of that and disarms it. It is disarmed while `disabled`.
 */
export function useStickyCtrl(disabled: boolean) {
  const [armed, setArmed] = useState(false)
  // Read as input arrives, which may be before a new state has been rendered.
  const isArmed = useRef(false)
  const arm = useCallback((next: boolean) => {
    isArmed.current = next
    setArmed(next)
  }, [])
  if (disabled && armed) setArmed(false)
  useLayoutEffect(() => {
    if (disabled) isArmed.current = false
  }, [disabled])

  const applyTo = useCallback(
    (data: string) => {
      // What begins with Escape is no typed character but, among others, a report of the mouse or
      // the focus, or an answer to the program, which must neither change nor use up the Ctrl.
      if (!isArmed.current || data.startsWith('\x1b')) return data
      arm(false)
      return withCtrl(data)
    },
    [arm],
  )

  return {
    armed,
    toggle: () => arm(!isArmed.current),
    disarm: () => arm(false),
    applyTo,
  }
}
