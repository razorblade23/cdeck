import { useState } from 'react'
import { useLiveSessions } from './api'
import { AttachCommand, StopSession } from './SessionControls'

/** The header's count of live Sessions, which opens a panel listing them all. */
export function SessionsMenu() {
  const [open, setOpen] = useState(false)
  const sessions = useLiveSessions().data
  // "?" rather than 0 when they can't be listed: that is not the same as nothing running.
  const count = sessions === undefined ? '…' : (sessions.list?.length ?? '?')

  return (
    <div style={{ position: 'relative', marginLeft: 'auto' }}>
      <button aria-expanded={open} onClick={() => setOpen((value) => !value)}>
        Sessions: {count}
      </button>
      {open && (
        <section
          aria-label="Live Sessions"
          style={{
            position: 'absolute',
            right: 0,
            top: 'calc(100% + 4px)',
            zIndex: 10,
            width: '24rem',
            maxWidth: '90vw',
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
            <button onClick={() => setOpen(false)}>Close</button>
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
                <small>
                  {session.project_name} · started{' '}
                  <time dateTime={session.started_at}>
                    {new Date(session.started_at).toLocaleString()}
                  </time>
                </small>
                <AttachCommand command={session.attach_command} />
                <StopSession taskId={session.task_id} title={session.task_title} />
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  )
}
