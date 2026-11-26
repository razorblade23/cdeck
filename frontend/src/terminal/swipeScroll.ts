// xterm.js 6.0.0 has no touch scrolling. Remove this once a stable release that has it is adopted
// (fixes: xtermjs/xterm.js#5563 and #5685, milestone 7.0.0).

import type { Terminal } from '@xterm/xterm'
import { hasTouchInput } from '../touch'
import { isKeyboardOpen } from './useKeyboardOpen'

/**
 * With touch input, have a swipe on the open terminal turn the mouse wheel on it, a notch for each
 * row the finger travels: swiping down turns it up, to what came before. So the wheel reaches
 * whatever takes it from a mouse, in the same way. While the on-screen keyboard is closed, a swipe
 * that scrolls takes the focus off the terminal. A tap is left to the browser. Returns a function
 * that stops this.
 */
export function scrollOnSwipe(terminal: Terminal): () => void {
  const element = terminal.element!
  const screen = element.querySelector('.xterm-screen')!
  // Or the browser would take a swipe to scroll or reload the page, and cut the touch off.
  element.style.touchAction = 'pinch-zoom'

  let from: number | undefined // how far down the wheel has followed the one finger of a swipe
  let scrolled = false // whether the present touch has turned the wheel

  function start(event: TouchEvent) {
    // More fingers than one make some other gesture.
    const swiping = event.touches.length === 1 && hasTouchInput()
    from = swiping ? event.touches[0].clientY : undefined
    scrolled = false
  }

  function move(event: TouchEvent) {
    if (from === undefined || event.touches.length !== 1) return
    const { clientX, clientY } = event.touches[0]
    const rowHeight = screen.clientHeight / terminal.rows
    const rows = Math.trunc((clientY - from) / rowHeight)
    if (rows === 0) return
    from += rows * rowHeight
    // The terminal may keep the focus with the keyboard closed, and a phone's browser would then
    // open the keyboard as the finger lifts. So the focus must go before that.
    if (!scrolled && !isKeyboardOpen()) terminal.blur()
    scrolled = true
    // One event to a row, as xterm.js reports at most one turn of the wheel for each.
    for (let row = 0; row < Math.abs(rows); row++) {
      element.dispatchEvent(
        new WheelEvent('wheel', {
          deltaMode: WheelEvent.DOM_DELTA_LINE,
          deltaY: -Math.sign(rows),
          clientX,
          clientY,
          cancelable: true,
        }),
      )
    }
  }

  function end(event: TouchEvent) {
    // Or a short swipe would count as a tap too, and click and focus the terminal.
    if (scrolled) event.preventDefault()
  }

  const stopped = new AbortController()
  const { signal } = stopped
  element.addEventListener('touchstart', start, { passive: true, signal })
  element.addEventListener('touchmove', move, { passive: true, signal })
  element.addEventListener('touchend', end, { signal })
  return () => stopped.abort()
}
