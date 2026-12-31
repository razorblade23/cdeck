import type { KeyboardEvent } from 'react'

/**
 * For the Tab key in a dialog: Tab and Shift+Tab go round its own controls instead of out to the
 * page behind it. With no control to go to, as while all are disabled, the focus stays put.
 */
export function keepFocusIn(event: KeyboardEvent<HTMLElement>, dialog: HTMLElement) {
  const controls = [
    ...dialog.querySelectorAll<HTMLElement>(
      'button, a[href], input, select, textarea, [tabindex="0"]',
    ),
  ].filter((e) => !(e as HTMLButtonElement).disabled)
  if (controls.length === 0) {
    event.preventDefault()
    return
  }
  const first = controls[0]
  const last = controls[controls.length - 1]
  const at = document.activeElement
  if (event.shiftKey && (at === first || at === dialog || !dialog.contains(at))) {
    event.preventDefault()
    last.focus()
  } else if (!event.shiftKey && (at === last || !dialog.contains(at))) {
    event.preventDefault()
    first.focus()
  }
}
