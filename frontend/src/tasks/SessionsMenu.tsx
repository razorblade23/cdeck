import { useState } from 'react'
import { IconButton } from '../IconButton'
import { LAYERS } from '../layers'
import { useNarrowScreen } from '../layout'
import { TerminalLink } from '../terminal/TerminalLink'
import { useLiveSessions } from './api'
import { AttachCommand, StopSession } from './SessionControls'
import { SessionStateMarker } from './SessionStateMarker'

/**
 * The header's button, with no count, which opens a panel listing every live Session. `onClose`
 * is called when the user closes the panel, and `onOpenTerminal` when a Terminal is opened from
 * it, which closes it too. A page that shows Sessions itself can take
 * that over with `showInPlace`, as for a TerminalLink.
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
  const narrow = useNarrowScreen()
  const sessions = useLiveSessions().data

  function close() {
    setOpen(false)
    onClose?.()
  }

  return (
    <div
      // Has the header positioned, for the panel to be placed against: see index.css.
      className={narrow ? 'phone-sessions-menu' : undefined}
      style={narrow ? { flexShrink: 0 } : { position: 'relative', marginLeft: 'auto' }}
    >
      {icon ? (
        <IconButton
          icon="layers"
          label="Sessions"
          expanded={open}
          opensBelow
          onClick={() => (open ? close() : setOpen(true))}
        />
      ) : (
        <button
          aria-expanded={open}
          onClick={() => (open ? close() : setOpen(true))}
          style={narrow ? { whiteSpace: 'nowrap' } : undefined}
        >
          Sessions
        </button>
      )}
      {open && (
        <section
          aria-label="Live Sessions"
          className={narrow ? 'popover header-popover phone-sessions' : 'popover header-popover'}
          style={{
            ...(narrow ? { left: 8, right: 8 } : { right: 0, width: '24rem', maxWidth: '90vw' }),
            zIndex: LAYERS.sessionsMenu,
            maxHeight: '70vh',
            overflowY: 'auto',
            overflowWrap: 'anywhere',
            padding: '0.75rem',
          }}
        >
          <header style={{ display: 'flex', justifyContent: 'space-between', gap: 8 }}>
            <h2 style={{ fontSize: '1rem', margin: 0 }}>Live Sessions</h2>
            <button onClick={close}>Close</button>
          </header>
          {sessions === undefined && <p>Loading…</p>}
          {sessions && sessions.error !== null && (
            <p role="alert">
              {sessions.error}
            </p>
          )}
          {sessions?.list?.length === 0 && <p>No Sessions are running.</p>}
          <ul style={{ listStyle: 'none', padding: 0, margin: 0 }}>
            {sessions?.list?.map((session) => (
              <li key={session.task_id} style={{ display: 'grid', gap: 4, marginTop: 12 }}>
                <strong>{session.task_title}</strong>
                <SessionStateMarker session={session} />
                <small>
                  {session.project_name} · started{' '}
                  <time dateTime={session.started_at}>
                    {new Date(session.started_at).toLocaleString()}
                  </time>
                </small>
                <TerminalLink
                  taskId={session.task_id}
                  showInPlace={showInPlace}
                  onOpen={() => {
                    setOpen(false)
                    onOpenTerminal?.(session.task_id)
                  }}
                />
                <AttachCommand session={session} />
                <StopSession
                  taskId={session.task_id}
                  title={session.task_title}
                  agent={session.agent}
                />
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  )
}
