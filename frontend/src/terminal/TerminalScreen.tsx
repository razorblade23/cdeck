import { FitAddon } from '@xterm/addon-fit'
import { Unicode11Addon } from '@xterm/addon-unicode11'
import { WebLinksAddon } from '@xterm/addon-web-links'
import { Terminal } from '@xterm/xterm'
import '@xterm/xterm/css/xterm.css'
import { useEffect, useRef } from 'react'
import { copyToClipboard } from './clipboard'
import { handleKeys } from './keys'

/** Why a Terminal's connection is over. */
export type Closed =
  | { kind: 'ended' } // the Session ended
  | { kind: 'refused'; reason: string; message: string } // no Terminal could be opened
  | { kind: 'lost' } // the connection dropped

/** A text message from the server. Terminal bytes come as binary messages. */
type ControlMessage = { type: 'ended' } | { type: 'error'; reason: string; message: string }

export const BACKGROUND = '#111111'

const MAX_SIZE = 1000 // the most columns or rows the server accepts

/**
 * The screen of a Task's Session, filling its parent, over a WebSocket of its own. Unmounting it
 * disconnects, which leaves the Session running. `onClosed` must be stable, as a new one would
 * reconnect. So does changing `readOnly`, which is a property of the connection: on a read-only
 * one the server drops all typed but the mouse wheel.
 */
export function TerminalScreen({
  taskId,
  readOnly,
  onClosed,
}: {
  taskId: number
  readOnly: boolean
  onClosed: (closed: Closed) => void
}) {
  const container = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const element = container.current!
    const terminal = new Terminal({
      allowProposedApi: true, // for `terminal.unicode`
      cursorBlink: true,
      fontFamily: 'ui-monospace, "Cascadia Mono", Menlo, Consolas, "DejaVu Sans Mono", monospace',
      fontSize: 14,
      theme: { background: BACKGROUND },
    })
    const fit = new FitAddon()
    terminal.loadAddon(fit)
    // Without this, xterm.js gives emoji one column where tmux gives them two.
    terminal.loadAddon(new Unicode11Addon())
    terminal.unicode.activeVersion = '11'
    // Plain URLs, opened in a new tab. Links a program marks as such (OSC 8) xterm.js opens in
    // one by itself, asking first, as their text needn't show where they lead.
    terminal.loadAddon(new WebLinksAddon())
    copyToClipboard(terminal)
    handleKeys(terminal)
    terminal.open(element)
    fit.fit()

    const size = () => ({
      columns: Math.min(terminal.cols, MAX_SIZE),
      rows: Math.min(terminal.rows, MAX_SIZE),
    })
    const url = new URL(`/ws/tasks/${taskId}/terminal`, window.location.href)
    url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:'
    for (const [name, value] of Object.entries(size())) url.searchParams.set(name, String(value))
    url.searchParams.set('read_only', String(readOnly))
    const socket = new WebSocket(url)
    socket.binaryType = 'arraybuffer'

    function send(data: string | Uint8Array<ArrayBuffer>) {
      if (socket.readyState === WebSocket.OPEN) socket.send(data)
    }
    const sendSize = () => send(JSON.stringify({ type: 'resize', ...size() }))

    let closed: Closed = { kind: 'lost' } // unless the server says otherwise before closing
    socket.onopen = sendSize // the window may have changed size while connecting
    socket.onmessage = ({ data }: MessageEvent<ArrayBuffer | string>) => {
      if (typeof data !== 'string') {
        terminal.write(new Uint8Array(data))
        return
      }
      const message = JSON.parse(data) as ControlMessage
      closed =
        message.type === 'ended'
          ? { kind: 'ended' }
          : { kind: 'refused', reason: message.reason, message: message.message }
    }
    socket.onclose = () => {
      terminal.options.disableStdin = true
      onClosed(closed)
    }

    const encoder = new TextEncoder()
    terminal.onData((data) => send(encoder.encode(data)))
    // Some mouse reports are bytes rather than text, one to a character.
    terminal.onBinary((data) => send(Uint8Array.from(data, (c) => c.charCodeAt(0))))
    terminal.onResize(sendSize)
    const observer = new ResizeObserver(() => fit.fit())
    observer.observe(element)
    terminal.focus()

    return () => {
      observer.disconnect()
      // Leaving is no news to anyone: the handlers go before the socket does.
      socket.onopen = socket.onmessage = socket.onclose = null
      socket.close()
      terminal.dispose()
    }
  }, [taskId, readOnly, onClosed])

  // The fit addon measures this element, so it must have no padding of its own.
  return <div ref={container} style={{ height: '100%', overflow: 'hidden' }} />
}
