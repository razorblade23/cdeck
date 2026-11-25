import { useState } from 'react'
import { BOARD_PATH, navigate } from '../navigation'
import { useProjects } from '../projects/api'
import { rememberProject } from '../projects/lastProject'
import { useTask } from '../tasks/api'
import { BACKGROUND, TerminalScreen, type Closed } from './TerminalScreen'
import { useCloseConfirmation } from './useCloseConfirmation'

/** A Task's Terminal, filling the window, under a bar that says whose Session it is. */
export function TerminalView({ taskId }: { taskId: number }) {
  const [closed, setClosed] = useState<Closed | null>(null)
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
          borderBottom: '1px solid #8884',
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
      </header>
      <main style={{ position: 'relative', flex: 1, minHeight: 0, padding: 4 }}>
        <TerminalScreen taskId={taskId} onClosed={setClosed} />
        {closed && <Notice closed={closed} onBack={backToBoard} />}
      </main>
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
