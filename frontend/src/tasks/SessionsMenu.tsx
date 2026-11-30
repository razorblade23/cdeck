import { useState } from 'react'
import { LAYERS } from '../layers'
import { useNarrowScreen } from '../layout'
import { TerminalLink } from '../terminal/TerminalLink'
import { useLiveSessions, useWaitingCount } from './api'
import { CopyableText } from './CopyableText'
import { StopSession } from './SessionControls'
import { SessionStateMarker } from './SessionStateMarker'

/**
 * The header's count of live Sessions, and of those waiting on you, which opens a panel listing
 * them all. `onClose` is called when the user closes the panel, and `onOpenTerminal` when a
 * Terminal is opened from it, which closes it too. A page that shows Sessions itself can take
 * that over with `showInPlace`, as for a TerminalLink. The Session of the Task `shownTaskId`,
 * already on screen, is left out of the count of those waiting on you.
 *
 * In the phone layout the button shows only the count of those waiting on you, and the panel spans
 * the width of the `<header>` this must then be in, under it.
 */
export function SessionsMenu({
  onClose,
  onOpenTerminal,
  showInPlace,
  shownTaskId,
}: {
  onClose?: () => void
  onOpenTerminal?: (taskId: number) => void
  showInPlace?: (taskId: number) => boolean
  shownTaskId?: number
}) {
  const [open, setOpen] = useState(false)
  const narrow = useNarrowScreen()
  const sessions = useLiveSessions().data
  // "?" rather than 0 when they can't be listed: that is not the same as nothing running.
  const count = sessions === undefined ? '…' : (sessions.list?.length ?? '?')
  const waiting = useWaitingCount(shownTaskId)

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
      <button
        aria-expanded={open}
        onClick={() => (open ? close() : setOpen(true))}
        style={narrow ? { whiteSpace: 'nowrap' } : undefined}
      >
        {narrow ? (
          // With no list there is no number waiting, and `count` says why: "…" or "?".
          `${waiting ?? count} waiting`
        ) : (
          <>
            Sessions: {count}
            {waiting ? ` · ${waiting} waiting` : null}
          </>
        )}
      </button>
      {open && (
        <section
          aria-label="Live Sessions"
          className={narrow ? 'popover phone-sessions' : 'popover'}
          style={{
            position: 'absolute',
            top: 'calc(100% + 4px)',
            ...(narrow ? { left: 8, right: 8 } : { right: 0, width: '24rem', maxWidth: '90vw' }),
            zIndex: LAYERS.sessionsMenu,
            maxHeight: '70vh',
            overflowY: 'auto',
            overflowWrap: 'anywhere',
            background: 'Canvas',
            border: '1px solid #8884',
            borderRadius: 6,
            boxShadow: '0 4px 16px #0004',
            padding: '0.75rem',
          }}
        >
          <header style={{ display: 'flex', justifyContent: 'space-between', gap: 8 }}>
            <h2 style={{ fontSize: '1rem', margin: 0 }}>Live Sessions</h2>
            <button onClick={close}>Close</button>
          </header>
          {sessions === undefined && <p>Loading…</p>}
          {sessions && sessions.error !== null && (
            <p role="alert" style={{ color: 'crimson' }}>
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
                <CopyableText text={session.attach_command} copyLabel="Copy attach command" />
                <StopSession taskId={session.task_id} title={session.task_title} />
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  )
}
