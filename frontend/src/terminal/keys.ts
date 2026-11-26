import type { Terminal } from '@xterm/xterm'

// Key codes, as xterm.js reads them, so that these match in any keyboard layout it does.
const ENTER = 13
const C = 67
const V = 86

// A newline in Claude Code is Escape then Enter.
const NEWLINE = '\x1b\r'

// What the keys of the key bar send, the arrows apart.
const SEQUENCES = {
  escape: '\x1b',
  tab: '\t',
  shiftTab: '\x1b[Z',
  interrupt: '\x03',
  newline: NEWLINE,
}

// The last character of what each arrow sends.
const ARROWS = { up: 'A', down: 'B', right: 'C', left: 'D' }

/** A key that can be sent to a Session without being typed. */
export type Key = keyof typeof SEQUENCES | keyof typeof ARROWS

const isArrow = (key: Key): key is keyof typeof ARROWS => key in ARROWS

/**
 * What a terminal sends for the key. The arrows differ while the program has asked for
 * application cursor keys.
 */
export function keySequence(key: Key, applicationCursorKeys: boolean): string {
  if (isArrow(key)) {
    return (applicationCursorKeys ? '\x1bO' : '\x1b[') + ARROWS[key]
  }
  return SEQUENCES[key]
}

/**
 * The typed text with Ctrl held for its first character: that one's control character, followed by
 * the rest, or the text as it is if there is no such combination.
 */
export function withCtrl(text: string): string {
  // Those with a control character in ASCII: letters, space and `@ [ \ ] ^ _`.
  if (!/^[ @-_a-z]/.test(text)) return text
  return String.fromCharCode(text.charCodeAt(0) & 0x1f) + text.slice(1)
}

/**
 * Make the keys that a terminal in a browser would get wrong behave as expected. Every other key
 * is left to xterm.js.
 */
export function handleKeys(terminal: Terminal) {
  // Called for keydown, keypress and keyup. Returning false keeps xterm.js's hands off the key.
  terminal.attachCustomKeyEventHandler((event) => {
    const { keyCode, ctrlKey, shiftKey, altKey, metaKey } = event
    if (keyCode === ENTER && shiftKey && !ctrlKey && !altKey && !metaKey) {
      // xterm.js would send a plain Enter.
      event.preventDefault() // no keypress, which would send that Enter after all
      if (event.type === 'keydown') terminal.input(NEWLINE)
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
