import { useRef, useState } from 'react'
import { flushSync } from 'react-dom'
import { QuickCapture } from '../ideas/QuickCapture'
import { BOARD_PATH, navigate } from '../navigation'
import { useProjects } from '../projects/api'
import { pickProject, readLastProjectId } from '../projects/lastProject'
import { useShortcut } from '../shortcuts'
import { useFocusBoard, type NowTask } from '../tasks/api'
import { SessionsMenu } from '../tasks/SessionsMenu'
import { BACKGROUND, type ScreenHandle } from '../terminal/TerminalScreen'
import { CurrentTask } from './CurrentTask'

/**
 * The Focus view, filling the window: only the current Task, which is the top one in Now unless you
 * switch to the other. The switch is not kept, so a reload shows the top of Now again. Its bar
 * also captures Ideas and counts the other Sessions waiting on you. Of the single-key shortcuts
 * only `i`, for quick capture, applies here, and not while typing, as in the Terminal.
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

  const [capturing, setCapturing] = useState(false)
  // Only once the Projects and the current Task are known, as capture starts from its Project.
  const canCapture = !loading && projects.data !== undefined
  useShortcut('i', () => setCapturing(true), canCapture)
  const screen = useRef<ScreenHandle>(null)
  // After a visit to the bar or to capture, so that the next key goes to Claude Code again.
  const focusScreen = () => screen.current?.focus()

  function closeCapture() {
    // At once, as nothing in the Terminal can take focus while capture is open.
    flushSync(() => setCapturing(false))
    focusScreen()
  }

  /** The Session of a Task in Now is shown here, switching to that Task if need be. */
  function showInPlace(taskId: number) {
    if (!now.some((t) => t.id === taskId)) return false
    // Picking the current Task is no switch: the top of Now is still what is followed.
    if (taskId !== current?.id) setSwitchedToId(taskId)
    return true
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
        <button onClick={() => navigate(BOARD_PATH)} style={{ flexShrink: 0 }}>
          Back to board
        </button>
        {current && now.length > 1 && (
          <TaskSwitcher tasks={now} currentId={current.id} onSwitch={setSwitchedToId} />
        )}
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: '1rem',
            marginLeft: 'auto',
            flexShrink: 0,
          }}
        >
          <button disabled={!canCapture} onClick={() => setCapturing(true)}>
            Capture idea
          </button>
          <SessionsMenu
            shownTaskId={current?.id}
            showInPlace={showInPlace}
            onClose={focusScreen}
            onOpenTerminal={focusScreen}
          />
        </div>
      </header>
      {/* Inert during capture, so that a Terminal appearing meanwhile, as after a Start, doesn't
          take the typing. */}
      <main
        inert={capturing}
        style={{ flex: 1, minHeight: 0, display: 'flex', flexDirection: 'column' }}
      >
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
            <CurrentTask
              key={current.id}
              task={current}
              readAt={board.dataUpdatedAt}
              screen={screen}
            />
          </>
        ) : (
          <EmptyNow />
        )}
      </main>
      {capturing && (
        <QuickCapture
          projects={projects.data ?? []}
          defaultProjectId={current?.project_id ?? project?.id ?? null}
          onClose={closeCapture}
        />
      )}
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
