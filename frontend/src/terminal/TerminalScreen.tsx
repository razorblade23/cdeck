import { FitAddon } from '@xterm/addon-fit'
import { SerializeAddon } from '@xterm/addon-serialize'
import { Unicode11Addon } from '@xterm/addon-unicode11'
import { WebLinksAddon } from '@xterm/addon-web-links'
import { Terminal } from '@xterm/xterm'
import '@xterm/xterm/css/xterm.css'
import { useEffect, useImperativeHandle, useLayoutEffect, useRef, type Ref } from 'react'
import { copyToClipboard } from './clipboard'
import { useNewlineKeys } from '../agents/api'
import { useTask } from '../tasks/api'
import { DEFAULT_NEWLINE, handleKeys, keySequence, newlineSequence, type Key } from './keys'
import { scrollOnSwipe } from './swipeScroll'
import { EMPTY_SCREEN_TEXT, type ScreenText } from './unwrap'

/** Why a Terminal is not showing its Session live. */
export type Status =
  | { kind: 'reconnecting'; why?: string } // trying again, after what `why` says went wrong
  | { kind: 'ended' } // the Session ended
  | { kind: 'no_session' } // the Task had no live Session to show
  | { kind: 'task_not_found' }

/** A text message from the server. Terminal bytes come as binary messages. */
type ControlMessage = { type: 'ended' } | { type: 'error'; reason: string; message: string }

/** What the owner of a Terminal's screen can ask of it. */
export type ScreenHandle = {
  /** Have what is typed go to the screen, and so to the Session. */
  focus: () => void
  /** Send the key as typed input, leaving the focus where it is. */
  press: (key: Key) => void
  /** Paste the text, as the browser's own paste does, leaving the focus where it is. */
  paste: (text: string) => void
  /**
   * The text now on the screen, a line to a row (xterm.js's wrapped rows joined), without what has
   * scrolled out of view; with the number of columns the Terminal has.
   */
  readText: () => ScreenText
  /** The name of the connection showing the Session live; null while none does. */
  liveConnection: () => string | null
}

export const BACKGROUND = '#111111'
export const FONT_FAMILY =
  'ui-monospace, "Cascadia Mono", Menlo, Consolas, "DejaVu Sans Mono", monospace'
export const FONT_SIZE = 14

const MAX_SIZE = 1000 // the most columns or rows the server accepts

// How long to wait before each try to reconnect in a row, the last one from then on.
const RETRY_DELAYS_MS = [500, 1000, 2000, 5000]
// A connection that showed the Session this long ends the row.
const SETTLED_MS = 5000

const RESET = '\x1bc'
const HIDE_CURSOR = '\x1b[?25l'
// A tmux client begins to draw with an escape sequence, and one that has nothing to draw prints
// why as plain text. Which sequence comes first depends on the user's tmux config.
const ESCAPE = 0x1b
// What a tmux client draws on, unless the user's tmux config turns it off.
const ALTERNATE_SCREEN = 1049

/**
 * The screen of a Task's Session, filling its parent, over a WebSocket of its own. A lost
 * connection is retried until the server says there is nothing to connect to, and meanwhile, and
 * from then on, the screen last shown stays. Unmounting it disconnects, which leaves the Session
 * running. `onStatus` is told null while the Session is shown live, and must be stable, as a new
 * one would start over. So does changing `readOnly`, which is a property of the connection: on a
 * read-only one the server drops all typed but the mouse wheel. Each new screen takes the keys,
 * unless `shouldFocus` says otherwise as it appears. What goes to the Session as text, typed or
 * not, goes as `rewriteInput` returns it. Files pasted without any text, as an image is, are given
 * to `onPasteFiles` instead, whether or not the Session is shown live.
 */
export function TerminalScreen({
  ref,
  taskId,
  readOnly,
  onStatus,
  shouldFocus,
  rewriteInput,
  onPasteFiles,
}: {
  ref?: Ref<ScreenHandle>
  taskId: number
  readOnly: boolean
  onStatus: (status: Status | null) => void
  shouldFocus?: () => boolean
  rewriteInput?: (data: string) => string
  onPasteFiles: (files: File[]) => void
}) {
  const container = useRef<HTMLDivElement>(null)
  const shownTerminal = useRef<Terminal>(null)
  const shownConnection = useRef<string>(null)
  // The Agent's newline, in a ref, as learning it must not start the screen over.
  // The Session's own Agent's, once the Task is read; until then the default's.
  const newlineKeys = useNewlineKeys(useTask(taskId).data?.agent)
  const newline = useRef(DEFAULT_NEWLINE)
  // The terminal itself drops input while there is no live Session to take it.
  useImperativeHandle(
    ref,
    () => ({
      focus: () => shownTerminal.current?.focus(),
      press: (key) => {
        const terminal = shownTerminal.current
        terminal?.input(keySequence(key, terminal.modes.applicationCursorKeysMode, newline.current))
      },
      paste: (text) => shownTerminal.current?.paste(text),
      readText: () =>
        shownTerminal.current
          ? {
              lines: visibleLines(shownTerminal.current),
              columns: shownTerminal.current.cols,
            }
          : EMPTY_SCREEN_TEXT,
      liveConnection: () => shownConnection.current,
    }),
    [],
  )
  // In refs, as new ones must not start the screen over.
  const asksForFocus = useRef(shouldFocus)
  const rewrites = useRef(rewriteInput)
  const takesFiles = useRef(onPasteFiles)
  useLayoutEffect(() => {
    asksForFocus.current = shouldFocus
    rewrites.current = rewriteInput
    takesFiles.current = onPasteFiles
    newline.current = (newlineKeys && newlineSequence(newlineKeys)) ?? DEFAULT_NEWLINE
  })

  useEffect(() => {
    const element = container.current!
    const terminal = new Terminal({
      allowProposedApi: true, // for `terminal.unicode`
      // Off, or an Option-click that selects nothing would send the Agent arrow keys.
      altClickMovesCursor: false,
      cursorBlink: true,
      disableStdin: true, // until there is a Session to type into
      fontFamily: FONT_FAMILY,
      fontSize: FONT_SIZE,
      // With tmux taking the mouse, the way to select in the browser on macOS, as Shift-drag is
      // elsewhere.
      macOptionClickForcesSelection: true,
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
    handleKeys(terminal, () => newline.current)
    const restoreLastScreen = keepLastScreen(terminal)
    terminal.open(element)
    // Keeps the on-screen keyboard down however the textarea gets the focus. `disableStdin` must
    // still go off on a read-only screen, as it would block the mouse wheel too.
    if (readOnly) terminal.textarea!.inputMode = 'none'
    const stopSwipeScroll = scrollOnSwipe(terminal)
    const stopFilePaste = takeFilePastes(element, (files) => takesFiles.current(files))
    shownTerminal.current = terminal
    fit.fit()

    const clamp = ({ cols, rows }: { cols: number; rows: number }) => ({
      columns: Math.min(cols, MAX_SIZE),
      rows: Math.min(rows, MAX_SIZE),
    })

    let socket: WebSocket
    let retry: number | undefined
    let failures = 0 // tries in a row
    let shown = false // whether any connection has shown the Session
    let live = false // whether the present one does

    function send(data: string | Uint8Array<ArrayBuffer>) {
      if (socket.readyState === WebSocket.OPEN) socket.send(data)
    }
    const sendSize = () => send(JSON.stringify({ type: 'resize', ...clamp(terminal) }))

    function connect() {
      const url = new URL(`/ws/tasks/${taskId}/terminal`, window.location.href)
      url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:'
      // A new name for each connection, which an image uploaded meanwhile gives.
      const name = connectionName()
      url.searchParams.set('connection', name)
      // The size the screen is to have. It takes it only once there is output to draw.
      const size = clamp(fit.proposeDimensions() ?? terminal)
      for (const [name, value] of Object.entries(size)) url.searchParams.set(name, String(value))
      url.searchParams.set('read_only', String(readOnly))
      socket = new WebSocket(url)
      socket.binaryType = 'arraybuffer'

      let message: ControlMessage | undefined
      let heard = false // whether any output has come
      let drawing = false // whether the output is a screen, rather than why there is none
      let liveSince: number | undefined

      socket.onmessage = ({ data }: MessageEvent<ArrayBuffer | string>) => {
        if (typeof data === 'string') {
          message = JSON.parse(data) as ControlMessage
          return
        }
        const output = new Uint8Array(data)
        if (!heard) {
          heard = true
          drawing = output[0] === ESCAPE
          if (drawing || !shown) terminal.write(RESET)
          if (drawing) {
            shown = live = true
            shownConnection.current = name
            liveSince = performance.now()
            terminal.options.disableStdin = false
            fit.fit() // the window may have changed size meanwhile
            sendSize()
            onStatus(null)
          }
        }
        // A client that ends without drawing, as when its Session has just gone, prints why.
        // That must not spoil a screen shown before.
        if (drawing || !shown) terminal.write(output)
      }

      socket.onclose = () => {
        live = false
        shownConnection.current = null
        terminal.options.disableStdin = true
        restoreLastScreen()
        const status = statusAfter(message, shown)
        onStatus(status)
        if (status.kind !== 'reconnecting') {
          terminal.blur()
          return
        }
        if (liveSince !== undefined && performance.now() - liveSince >= SETTLED_MS) failures = 0
        const delay = RETRY_DELAYS_MS[Math.min(failures++, RETRY_DELAYS_MS.length - 1)]
        retry = window.setTimeout(connect, delay)
      }
    }

    const encoder = new TextEncoder()
    terminal.onData((data) => send(encoder.encode(rewrites.current?.(data) ?? data)))
    // Some mouse reports are bytes rather than text, one to a character.
    terminal.onBinary((data) => send(Uint8Array.from(data, (c) => c.charCodeAt(0))))
    terminal.onResize(sendSize)
    // A screen no longer live keeps its size, as shrinking it would lose lines of it.
    const observer = new ResizeObserver(() => {
      if (live) fit.fit()
    })
    observer.observe(element)
    if (asksForFocus.current?.() ?? true) terminal.focus()
    connect()

    return () => {
      window.clearTimeout(retry)
      observer.disconnect()
      // Leaving is no news to anyone: the handlers go before the socket does.
      socket.onmessage = socket.onclose = null
      socket.close()
      shownConnection.current = null
      stopSwipeScroll()
      stopFilePaste()
      terminal.dispose()
    }
  }, [taskId, readOnly, onStatus])

  // The fit addon measures this element, so it must have no padding of its own.
  return <div ref={container} style={{ height: '100%', overflow: 'hidden' }} />
}

/** A name for a connection that no other has: 128 random bits in hex. */
function connectionName(): string {
  // Not `randomUUID`, which browsers withhold over plain HTTP to another machine.
  const bytes = crypto.getRandomValues(new Uint8Array(16))
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('')
}

/**
 * Give `take` the files of every paste in `element` that has files and no text. Any other paste is
 * left to xterm.js, which pastes the text. Returns a function that stops this.
 */
function takeFilePastes(element: HTMLElement, take: (files: File[]) => void): () => void {
  function paste(event: ClipboardEvent) {
    const data = event.clipboardData
    if (!data || data.getData('text/plain') !== '' || data.files.length === 0) return
    // xterm.js would paste the empty text.
    event.preventDefault()
    event.stopPropagation()
    take(Array.from(data.files))
  }
  // As the event goes down, before it reaches xterm.js.
  element.addEventListener('paste', paste, true)
  return () => element.removeEventListener('paste', paste, true)
}

/**
 * The lines of the rows in view. A line xterm.js wrapped is joined up again. Blanks at the end of a
 * row that runs on are kept, as they are inside the line.
 */
function visibleLines(terminal: Terminal): string[] {
  const buffer = terminal.buffer.active
  const lines: string[] = []
  for (let row = 0; row < terminal.rows; row++) {
    const line = buffer.getLine(buffer.viewportY + row)
    // A row that runs on into the next keeps its blanks, as they are inside the line.
    const runsOn = buffer.getLine(buffer.viewportY + row + 1)?.isWrapped ?? false
    const text = line?.translateToString(!runsOn) ?? ''
    if (row > 0 && line?.isWrapped) lines[lines.length - 1] += text
    else lines.push(text)
  }
  return lines
}

/**
 * As its client exits, tmux clears the screen and then leaves the alternate screen, which it does
 * at no other time. A user's tmux config may keep it off that screen, and then it only clears. A
 * viewer far behind may get only part of that, or none. This saves the screen before it is cleared
 * or left, and returns a function that, once all output so far is drawn, puts the saved one back
 * if the screen has since been left, or is still cleared.
 */
function keepLastScreen(terminal: Terminal): () => void {
  const serializer = new SerializeAddon()
  terminal.loadAddon(serializer)
  let saved: string | undefined
  let left = false

  // Nothing on it but, at most, the line a tmux client says goodbye with, such as `[exited]`.
  function blank() {
    const buffer = terminal.buffer.active
    let text = ''
    for (let row = 0; row < terminal.rows; row++) {
      text += buffer.getLine(buffer.baseY + row)?.translateToString(true) ?? ''
    }
    return /^(\[[^\]]*\])?$/.test(text.trim())
  }

  function save() {
    // Without what has scrolled away, which tmux keeps itself.
    if (!blank()) saved = serializer.serialize({ excludeModes: true, scrollback: 0 })
  }

  // Each handler returns false, which leaves the sequence to be carried out as usual.
  terminal.parser.registerCsiHandler({ final: 'J' }, (params) => {
    if (params[0] === 2) save()
    return false
  })
  terminal.parser.registerCsiHandler({ prefix: '?', final: 'h' }, (params) => {
    if (params.includes(ALTERNATE_SCREEN)) left = false
    return false
  })
  terminal.parser.registerCsiHandler({ prefix: '?', final: 'l' }, (params) => {
    if (params.includes(ALTERNATE_SCREEN)) {
      save() // in case the clear never came
      left = true
    }
    return false
  })

  return () =>
    terminal.write('', () => {
      if (saved !== undefined && (left || blank())) terminal.write(RESET + saved + HIDE_CURSOR)
      left = false
    })
}

/** What a connection's close means, given the last the server said over it. */
function statusAfter(message: ControlMessage | undefined, shown: boolean): Status {
  if (message === undefined) return { kind: 'reconnecting' }
  if (message.type === 'ended') return { kind: 'ended' }
  if (message.reason === 'task_not_found') return { kind: 'task_not_found' }
  // A Session that was shown and is now gone has ended.
  if (message.reason === 'no_session') return { kind: shown ? 'ended' : 'no_session' }
  return { kind: 'reconnecting', why: message.message } // such as tmux not answering
}
