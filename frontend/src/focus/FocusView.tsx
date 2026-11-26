import { useState } from 'react'
import { BOARD_PATH, navigate } from '../navigation'
import { useProjects } from '../projects/api'
import { pickProject, readLastProjectId } from '../projects/lastProject'
import { useFocusBoard, type NowTask } from '../tasks/api'
import { BACKGROUND } from '../terminal/TerminalScreen'
import { CurrentTask } from './CurrentTask'

/**
 * The Focus view, filling the window: only the current Task, which is the top one in Now unless you
 * switch to the other. The switch is not kept, so a reload shows the top of Now again. None of the
 * board's single-key shortcuts apply here.
 */
export function FocusView() {
  const projects = useProjects()
  // Read once: another tab changing its board's Project must change nothing here.
  const [lastProjectId] = useState(readLastProjectId)
  const project = pickProject(projects.data ?? [], lastProjectId)
  const board = useFocusBoard(project?.id ?? null)
  const [switchedToId, setSwitchedToId] = useState<number | null>(null)

  // Without a Project there is no board to read, and nothing can be in Now.
  const now = project ? (board.data?.now ?? []) : []
  const current = now.find((t) => t.id === switchedToId) ?? now[0]
  const loading = projects.isPending || (project !== null && board.isPending)
  // A failed refetch, as while cdeck restarts, keeps what was last loaded, and any open drafts.
  const unloaded = !projects.data || (project !== null && !board.data)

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
        <button onClick={() => navigate(BOARD_PATH)} style={{ flexShrink: 0 }}>
          Back to board
        </button>
        {current && now.length > 1 && (
          <TaskSwitcher tasks={now} currentId={current.id} onSwitch={setSwitchedToId} />
        )}
      </header>
      <main style={{ flex: 1, minHeight: 0, display: 'flex', flexDirection: 'column' }}>
        {loading ? (
          <p style={{ padding: '0 1rem' }}>Loading…</p>
        ) : unloaded ? (
          <p role="alert" style={{ padding: '0 1rem' }}>
            {projects.data ? 'Could not load the current Task.' : 'Backend unreachable.'}
          </p>
        ) : current ? (
          <>
            {board.data?.sessions_error && (
              <p
                role="alert"
                style={{ color: 'crimson', overflowWrap: 'anywhere', margin: 0, padding: '0 1rem' }}
              >
                Sessions are unavailable: {board.data.sessions_error}
              </p>
            )}
            {/* Its own for each Task: a draft, a refusal or a Terminal never carries over. */}
            <CurrentTask key={current.id} task={current} readAt={board.dataUpdatedAt} />
          </>
        ) : (
          <EmptyNow />
        )}
      </main>
    </div>
  )
}

/** Switches between the Tasks in Now. */
function TaskSwitcher({
  tasks,
  currentId,
  onSwitch,
}: {
  tasks: NowTask[]
  currentId: number
  onSwitch: (taskId: number) => void
}) {
  return (
    <div role="group" aria-label="Tasks in Now" style={{ display: 'flex', gap: 4, minWidth: 0 }}>
      {tasks.map((task) => (
        <button
          key={task.id}
          aria-pressed={task.id === currentId}
          title={`${task.project_name} · ${task.title}`}
          onClick={() => onSwitch(task.id)}
          style={{
            maxWidth: '20rem',
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            whiteSpace: 'nowrap',
            fontWeight: task.id === currentId ? 'bold' : 'normal',
          }}
        >
          {task.title}
        </button>
      ))}
    </div>
  )
}

function EmptyNow() {
  return (
    <div style={{ padding: '2rem', textAlign: 'center' }}>
      <p>Now is empty, so there is no Task to focus on.</p>
      <button onClick={() => navigate(BOARD_PATH)}>Go to the board</button>
    </div>
  )
}
