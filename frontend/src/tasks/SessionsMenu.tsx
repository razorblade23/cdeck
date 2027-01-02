import { useEffect, useEffectEvent, useLayoutEffect, useRef, useState } from 'react'
import { copyText, type CopyOutcome } from '../copyText'
import { IconButton } from '../IconButton'
import { Icon } from '../icons'
import { LAYERS } from '../layers'
import { useNarrowScreen } from '../layout'
import { useBackToClose } from '../navigation'
import { isTextField } from '../shortcuts'
import { TerminalLink } from '../terminal/TerminalLink'
import { useLiveSessions, type LiveSession } from './api'
import { Elapsed } from './Elapsed'
import { StopSession } from './SessionControls'
import { nextRows, rowToFocus, type Rows } from './sessionRows'
import { SessionStateMarker } from './SessionStateMarker'

// How long a copy says that it is done.
const COPIED_MS = 2000

/**
 * The header's button, with no count, which opens a panel listing every live Session. `onClose`
 * is called when the user closes the panel, other than by a press outside it, whose focus is left
 * where the press puts it; without `onClose` the focus goes to the button. `onOpenTerminal` is
 * called when a Terminal is opened from the panel, which closes it too. A page that shows Sessions
 * itself can take that over with `showInPlace`, as for a TerminalLink.
 *
 * In the phone layout the panel spans the width of the `<header>` this must then be in, under it.
 * With `icon`, the button is the layers icon alone, which names itself in a tooltip: for the wide
 * layout's header, and the bars of the Terminal page and the Focus view in the phone layout.
 */
export function SessionsMenu({
  onClose,
  onOpenTerminal,
  showInPlace,
  icon = false,
}: {
  onClose?: () => void
  onOpenTerminal?: (taskId: number) => void
  showInPlace?: (taskId: number) => boolean
  icon?: boolean
}) {
  const [open, setOpen] = useState(false)
  const root = useRef<HTMLDivElement>(null)
  const narrow = useNarrowScreen()
  const sessions = useLiveSessions().data

  function close() {
    setOpen(false)
    if (onClose) onClose()
    else root.current?.querySelector('button')?.focus() // the first is the one that opens it
  }
  useBackToClose(close, open)

  // Not useEscape, which leaves Escape to whatever is open over the page, as this is. Typed in a
  // Terminal, it is the Agent's.
  const onKey = useEffectEvent((event: KeyboardEvent) => {
    if (event.key === 'Escape' && !isTextField(event.target)) close()
  })
  useEffect(() => {
    if (!open) return
    const onPress = (event: PointerEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false)
    }
    const onKeyDown = (event: KeyboardEvent) => onKey(event)
    // Before the page has it, as a Terminal keeps its presses to itself.
    window.addEventListener('pointerdown', onPress, true)
    window.addEventListener('keydown', onKeyDown)
    return () => {
      window.removeEventListener('pointerdown', onPress, true)
      window.removeEventListener('keydown', onKeyDown)
    }
  }, [open])

  const toggle = () => (open ? close() : setOpen(true))

  return (
    <div
      ref={root}
      // The phone's has the header positioned, for the panel to be placed against: see index.css.
      className={narrow ? 'phone-sessions-menu' : 'sessions-menu'}
    >
      {icon ? (
        <IconButton icon="layers" label="Sessions" expanded={open} opensBelow onClick={toggle} />
      ) : (
        <button aria-expanded={open} onClick={toggle}>
          Sessions
        </button>
      )}
      {open && (
        <SessionsPanel
          list={sessions?.list ?? null}
          error={sessions?.error ?? null}
          narrow={narrow}
          onClose={close}
          showInPlace={showInPlace}
          onOpened={(taskId) => {
            setOpen(false)
            onOpenTerminal?.(taskId)
          }}
        />
      )}
    </div>
  )
}

/** What the button opens. `list` is null until it has been read, and while it can't be. */
function SessionsPanel({
  list,
  error,
  narrow,
  onClose,
  showInPlace,
  onOpened,
}: {
  list: LiveSession[] | null
  error: string | null
  narrow: boolean
  onClose: () => void
  showInPlace?: (taskId: number) => boolean
  onOpened: (taskId: number) => void
}) {
  const panel = useRef<HTMLElement>(null)
  const [rows, setRows] = useState<Rows | null>(null)
  const now = list && nextRows(rows, list.map((session) => session.task_id))
  if (now && now !== rows) setRows(now)

  // The focus of a row that leaves, as after its Stop, goes to one near it, never to the body.
  const leftWithFocus = useRef<number | null>(null)
  const shown = useRef<number[]>([])
  useLayoutEffect(() => {
    const ids = list?.map((session) => session.task_id) ?? []
    const left = leftWithFocus.current
    if (left !== null) {
      const next = rowToFocus(shown.current, left, ids)
      const to = next === null ? '.sessions-head button' : `[data-task="${next}"] > .session-link`
      panel.current?.querySelector<HTMLElement>(to)?.focus()
    }
    leftWithFocus.current = null
    shown.current = ids
  }, [list])

  return (
    <section
      ref={panel}
      aria-label="Live Sessions"
      className={`popover header-popover sessions-panel${narrow ? ' phone-sessions' : ''}`}
      style={{ zIndex: LAYERS.sessionsMenu }}
    >
      <div className="sessions-head">
        <h2>Live Sessions</h2>
        {list !== null && list.length > 0 && <span className="desk-count">{list.length}</span>}
        <IconButton icon="close" label="Close" onClick={onClose} />
      </div>
      {error !== null ? (
        <p role="alert" className="sessions-note">
          {error}
        </p>
      ) : list === null ? (
        <p className="sessions-note">Loading…</p>
      ) : list.length === 0 ? (
        <p className="sessions-note">No Sessions are running.</p>
      ) : (
        <ul className="sessions-list">
          {list.map((session) => (
            <SessionRow
              key={session.task_id}
              session={session}
              added={now?.added.includes(session.task_id) ?? false}
              showInPlace={showInPlace}
              onOpened={() => onOpened(session.task_id)}
              onLeftWithFocus={() => {
                leftWithFocus.current = session.task_id
              }}
            />
          ))}
        </ul>
      )}
    </section>
  )
}

/** A live Session: a link to its Terminal, its attach command to copy, and Stop. */
function SessionRow({
  session,
  added,
  showInPlace,
  onOpened,
  onLeftWithFocus,
}: {
  session: LiveSession
  /** It began while the panel was open, and fades in. */
  added: boolean
  showInPlace?: (taskId: number) => boolean
  onOpened: () => void
  /** Called as the row is taken out of the page while the focus is in it. */
  onLeftWithFocus: () => void
}) {
  const row = useRef<HTMLLIElement>(null)
  const leave = useEffectEvent(onLeftWithFocus)
  useLayoutEffect(() => {
    const element = row.current
    // A layout effect ends before its elements go, while the focus is still in them.
    return () => {
      if (element?.contains(document.activeElement)) leave()
    }
  }, [])

  return (
    <li
      ref={row}
      className="session-row"
      data-task={session.task_id}
      data-added={added || undefined}
    >
      <TerminalLink taskId={session.task_id} showInPlace={showInPlace} onOpen={onOpened}>
        <span className="session-room" />
        <Icon name="terminal" />
        <span className="session-title">{session.task_title}</span>
        <span className="session-meta">
          {/* A dot stays with what it follows, so that no line begins with one. */}
          <SessionStateMarker session={session} />
          {'\u00a0· '}
          {session.project_name}
          {'\u00a0· '}
          <span className="session-age">
            started <Elapsed since={session.started_at} /> ago
          </span>
        </span>
      </TerminalLink>
      {session.attach_command ? (
        <CopyAttachCommand command={session.attach_command} />
      ) : (
        session.attach_blocked && (
          <p className="card-expand session-blocked">{session.attach_blocked}</p>
        )
      )}
      <StopSession
        taskId={session.task_id}
        title={session.task_title}
        agent={session.agent}
        icon
      />
    </li>
  )
}

/** The attach command as an icon that copies it. Should that fail, it shows it, selected. */
function CopyAttachCommand({ command }: { command: string }) {
  // An object for each try, so that a second one counts anew.
  const [result, setResult] = useState<{ outcome: CopyOutcome } | null>(null)
  const code = useRef<HTMLElement>(null)
  const copied = result?.outcome === 'copied'
  const failed = result?.outcome === 'failed'

  useEffect(() => {
    if (result?.outcome === 'failed' && code.current) {
      window.getSelection()?.selectAllChildren(code.current)
    }
    if (result?.outcome !== 'copied') return
    const timer = window.setTimeout(() => setResult(null), COPIED_MS)
    return () => window.clearTimeout(timer)
  }, [result])

  return (
    <>
      <span className="session-copy" data-copied={copied || undefined}>
        <IconButton
          icon={copied ? 'check' : 'copy'}
          label={copied ? 'Copied' : 'Copy attach command'}
          detail={copied ? null : command}
          onClick={() => void copyText(command).then((outcome) => setResult({ outcome }))}
        />
      </span>
      <span role="status" className={failed ? 'card-expand session-uncopied' : 'sr-only'}>
        {copied && 'Copied'}
        {failed && (
          <>
            Could not copy. Copy the selected text.
            <code ref={code}>{command}</code>
          </>
        )}
      </span>
    </>
  )
}
