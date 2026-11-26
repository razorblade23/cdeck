import type { Terminal } from '@xterm/xterm'

/** Why the user's **Paste** or **Copy all** did nothing, with no clipboard for the page. */
export const noClipboard = (action: 'paste' | 'copy') =>
  // Browsers have no clipboard API over plain HTTP to another machine.
  `Can’t ${action}: the browser gives this page no clipboard. Use HTTPS or localhost.`

/** The same, for a clipboard that is there: what the browser `refused`, as `error` may explain. */
export function clipboardRefused(action: 'paste' | 'copy', refused: string, error: unknown) {
  const detail = error instanceof Error ? ` (${error.message})` : ''
  return `Can’t ${action}: the browser refused ${refused}${detail}`
}

/**
 * Put what the Session copies, as tmux sends it in an OSC 52 sequence, on the browser's
 * clipboard. Writing only: a request to read the clipboard gets no answer.
 *
 * Not `@xterm/addon-clipboard`, which answers read requests, and whose version 0.2.0 drops a
 * copy with an empty selection field, which is how tmux sends one.
 */
export function copyToClipboard(terminal: Terminal) {
  terminal.parser.registerOscHandler(52, (sequence) => {
    const [selection, data] = sequence.split(';')
    // Empty or `c` is the clipboard; the others, such as X11's primary selection, are left.
    if (selection === '' || selection.includes('c')) {
      const text = decode(data ?? '')
      // No clipboard API over plain HTTP to another machine, and a browser may refuse a write,
      // such as from a page without focus. Either way the copy is dropped.
      if (text) navigator.clipboard?.writeText(text).catch(() => {})
    }
    return true
  })
}

/** The UTF-8 text in base64, or '' for anything else, such as the `?` of a read request. */
function decode(base64: string): string {
  try {
    const bytes = Uint8Array.from(atob(base64), (c) => c.charCodeAt(0))
    return new TextDecoder().decode(bytes)
  } catch {
    return ''
  }
}
