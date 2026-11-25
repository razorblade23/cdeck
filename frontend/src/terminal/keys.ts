import type { Terminal } from '@xterm/xterm'

// Key codes, as xterm.js reads them, so that these match in any keyboard layout it does.
const ENTER = 13
const C = 67
const V = 86

/**
 * Make the keys that a terminal in a browser would get wrong behave as expected. Every other key
 * is left to xterm.js.
 */
export function handleKeys(terminal: Terminal) {
  // Called for keydown, keypress and keyup. Returning false keeps xterm.js's hands off the key.
  terminal.attachCustomKeyEventHandler((event) => {
    const { keyCode, ctrlKey, shiftKey, altKey, metaKey } = event
    if (keyCode === ENTER && shiftKey && !ctrlKey && !altKey && !metaKey) {
      // A newline in Claude Code is Escape then Enter. xterm.js would send a plain Enter.
      event.preventDefault() // no keypress, which would send that Enter after all
      if (event.type === 'keydown') terminal.input('\x1b\r')
      return false
    }
    if (!ctrlKey || shiftKey || altKey || metaKey) return true
    // Not prevented, so the browser pastes or copies, which xterm.js listens for. This needs no
    // clipboard permission, and works over plain HTTP too.
    if (keyCode === V) return false
    if (keyCode === C) return !terminal.hasSelection() // else it interrupts
    return true
  })
}
