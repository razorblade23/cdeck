import { useState } from 'react'
import { BOARD_PATH, navigate } from '../navigation'
import { useProjects } from '../projects/api'
import { rememberProject } from '../projects/lastProject'
import { useTask } from '../tasks/api'
import { BACKGROUND, TerminalScreen, type Closed } from './TerminalScreen'
import { useCloseConfirmation } from './useCloseConfirmation'

const READ_ONLY_COLOUR = '#ffbf00'

/** A Task's Terminal, filling the window, under a bar that says whose Session it is. */
export function TerminalView({ taskId }: { taskId: number }) {
  const [closed, setClosed] = useState<Closed | null>(null)
  const [readOnly, setReadOnly] = useState(false) // not kept: a reload is interactive again
  const task = useTask(taskId).data
  const project = useProjects().data?.find((p) => p.id === task?.project_id)
  useCloseConfirmation(!hasNoSession(closed))

  function backToBoard() {
    if (task) rememberProject(task.project_id)
    navigate(BOARD_PATH)
  }

  return (
    <div
      style={{
        position: 'fixed',
        inset: 0,
        display: 'flex',
        flexDirection: 'column',
        colorScheme: 'dark',
        background: BACKGROUND,
        color: '#eeeeee',
      }}
    >
      <header
        style={{
          display: 'flex',
          alignItems: 'center',
          gap: '1rem',
          padding: '0.5rem 1rem',
          borderBottom: `1px solid ${readOnly ? READ_ONLY_COLOUR : '#8884'}`,
          background: readOnly ? '#3a2a00' : undefined,
        }}
      >
        <button onClick={backToBoard} style={{ flexShrink: 0 }}>
          Back to board
        </button>
        {task && (
          <h1
            title={task.title}
            style={{
              fontSize: '1rem',
              margin: 0,
              minWidth: 0,
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              whiteSpace: 'nowrap',
            }}
          >
            {project && <span style={{ fontWeight: 'normal' }}>{project.name} · </span>}
            {task.title}
          </h1>
        )}
        <ReadOnlyToggle readOnly={readOnly} disabled={closed !== null} onChange={setReadOnly} />
      </header>
      <main style={{ position: 'relative', flex: 1, minHeight: 0, padding: 4 }}>
        <TerminalScreen taskId={taskId} readOnly={readOnly} onClosed={setClosed} />
        {closed && <Notice closed={closed} onBack={backToBoard} />}
      </main>
    </div>
  )
}

/** Switches a Terminal between interactive and read-only, and says when it is the latter. */
function ReadOnlyToggle({
  readOnly,
  disabled,
  onChange,
}: {
  readOnly: boolean
  disabled: boolean
  onChange: (readOnly: boolean) => void
}) {
  return (
    <div style={{ display: 'flex', gap: '1rem', marginLeft: 'auto', whiteSpace: 'nowrap' }}>
      {readOnly && (
        <strong role="status" style={{ color: READ_ONLY_COLOUR }}>
          Read-only: typing does nothing
        </strong>
      )}
      <label>
        <input
          type="checkbox"
          checked={readOnly}
          disabled={disabled}
          onChange={(event) => onChange(event.target.checked)}
        />{' '}
        Read-only
      </label>
    </div>
  )
}

/** Whether the Session is known to be over, or there never was one. */
function hasNoSession(closed: Closed | null): boolean {
  if (closed?.kind === 'ended') return true
  if (closed?.kind !== 'refused') return false
  return closed.reason === 'task_not_found' || closed.reason === 'no_session'
}

/** Why the Terminal is no longer, or never was, connected. */
function Notice({ closed, onBack }: { closed: Closed; onBack: () => void }) {
  return (
    <div
      role="alert"
      style={{
        position: 'absolute',
        top: '1rem',
        left: '50%',
        transform: 'translateX(-50%)',
        zIndex: 10, // above the terminal's own layers
        width: 'max-content',
        maxWidth: '90%',
        overflowWrap: 'anywhere',
        textAlign: 'center',
        background: '#222222',
        border: '1px solid #8886',
        borderRadius: 6,
        padding: '0.75rem 1.5rem',
      }}
    >
      <p style={{ margin: '0 0 0.5rem' }}>{describe(closed)}</p>
      <button onClick={onBack}>Go to the board</button>
    </div>
  )
}

function describe(closed: Closed): string {
  if (closed.kind === 'ended') return 'Session ended.'
  if (closed.kind === 'lost') return 'Connection lost. Reload the page to reconnect.'
  if (closed.reason === 'task_not_found') return 'This Task does not exist.'
  if (closed.reason === 'no_session') return 'This Task has no live Session.'
  return closed.message
}
