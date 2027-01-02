import { useEffect, useLayoutEffect, useRef } from 'react'

/**
 * Keeps the keyboard focus off the page's body as you answer a Gate: the buttons are disabled
 * while the Answer is on its way, and go with the dock once it is taken. Refused, the focus goes
 * back to the button you pressed; taken, to the Run's title.
 */
export function useGateFocus(error: unknown) {
  const dock = useRef<HTMLElement>(null)
  const pressed = useRef<string | null>(null)
  const back = () =>
    dock.current?.querySelector<HTMLElement>(`[data-answer="${pressed.current}"]`)?.focus()

  useLayoutEffect(() => {
    const page = dock.current?.closest('.run-page')
    return () => {
      if (pressed.current === null) return
      // Once the dock is gone from the page.
      queueMicrotask(() => {
        if (document.activeElement !== document.body) return
        page?.querySelector<HTMLElement>('.run-page-title')?.focus()
      })
    }
  }, [])
  useEffect(() => {
    // A question that is asked has the focus in its dialog, and is left with it.
    if (error && document.activeElement === document.body) back()
  }, [error])

  return {
    dock,
    /** Call as an Answer is sent. */
    sent: (answer: string) => {
      pressed.current = answer
    },
    back,
  }
}
