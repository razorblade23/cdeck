import { useRef, useState } from 'react'
import { flushSync } from 'react-dom'
import { QuickCapture } from '../ideas/QuickCapture'
import { BOARD_PATH, navigate } from '../navigation'
import { useProjects, type Project } from '../projects/api'
import { pickProject, readLastProjectId } from '../projects/lastProject'
import { useShortcut } from '../shortcuts'
import {
  useFocusBoard,
  useMoveTask,
  wipRefusal,
  type NowTask,
  type Task,
  type TaskMove,
} from '../tasks/api'
import { SessionsMenu } from '../tasks/SessionsMenu'
import { useSessionOpening } from '../tasks/useSessionOpening'
import { BACKGROUND, type ScreenHandle } from '../terminal/TerminalScreen'
import { CurrentTask } from './CurrentTask'

/** For the view's own use of the opening flow, which only asks for Swaps and opens no Session. */
const stayHere = () => {}

/**
 * The Focus view, filling the window: only the current Task, which is the top one in Now unless you
 * switch to the other. The switch lasts while that Task stays in Now and is not kept, so a reload
 * shows the top of Now again. With Now empty, it offers the top Next Task of the Project last
 * viewed. Its bar also captures Ideas and counts the other Sessions waiting on you. Of the
 * single-key shortcuts only `i`, for quick capture, applies here, and not while typing, as in the
 * Terminal.
 */
export function FocusView() {
  const projects = useProjects()
  // Read once: another tab changing its board's Project must change nothing here.
  const [lastProjectId] = useState(readLastProjectId)
  const project = pickProject(projects.data ?? [], lastProjectId)
  const board = useFocusBoard(project?.id ?? null)
  const [switchedToId, setSwitchedToId] = useState<number | null>(null)
  // Here, not with the buttons: the Task moves on screen at once, which unmounts them.
  const finish = useMoveTask(project?.id ?? 0)
  const pull = useMoveTask(project?.id ?? 0)
  const { askForSwap, dialogs } = useSessionOpening(stayHere)

  // Without a Project there is no board to read, and nothing can be in Now.
  const now = project ? (board.data?.now ?? []) : []
  const current = now.find((t) => t.id === switchedToId) ?? now[0]
  // A switch ends once its Task leaves Now, so that its return doesn't take over. A move to Done
  // still under way doesn't count yet: if refused, the Task is back and still the current one.
  const switchedToLeft = board.data !== undefined && !now.some((t) => t.id === switchedToId)
  const finishingSwitchedTo = finish.isPending && finish.variables.taskId === switchedToId
  if (switchedToId !== null && switchedToLeft && !finishingSwitchedTo) setSwitchedToId(null)
  // A pulled Task moves on screen before the server has agreed: it shows once that is certain.
  const pulling = pull.isPending && pull.variables.taskId === current?.id
  const loading = projects.isPending || (project !== null && board.isPending)
  // A failed refetch, as while cdeck restarts, keeps what was last loaded, and any open drafts.
  const unloaded = !projects.data || (project !== null && !board.data)
  // A full Now is not shown as an error: it asks for a Swap instead.
  const moveError = [finish.error, pull.error].find((error) => error && !wipRefusal(error))

  function pullIntoNow(move: TaskMove & { taskId: number }) {
    pull.mutate(move, {
      onError: (error) => {
        const nowTasks = wipRefusal(error)
        if (nowTasks) {
          askForSwap({ nowTasks, retry: (swap) => pullIntoNow({ ...move, ...swap }) })
        }
      },
    })
  }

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
        {moveError && (
          <p
            role="alert"
            style={{ color: 'crimson', overflowWrap: 'anywhere', margin: 0, padding: '0 1rem' }}
          >
            Could not move the Task: {moveError.message}
          </p>
        )}
        {loading ? (
          <p style={{ padding: '0 1rem' }}>Loading…</p>
        ) : unloaded ? (
          <p role="alert" style={{ padding: '0 1rem' }}>
            {projects.data ? 'Could not load the current Task.' : 'Backend unreachable.'}
          </p>
        ) : pulling ? (
          <p style={{ padding: '0 1rem' }}>Pulling into Now…</p>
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
              finishDisabled={finish.isPending}
              onFinish={(stopSession) =>
                finish.mutate({
                  taskId: current.id,
                  column: 'done',
                  position: 0,
                  stop_session: stopSession,
                })
              }
            />
          </>
        ) : board.isPlaceholderData ? (
          // The board at hand is still another Project's, whose Next is not the one to offer.
          <p style={{ padding: '0 1rem' }}>Loading…</p>
        ) : (
          <EmptyNow
            project={project}
            nextTask={board.data?.next[0]}
            onPull={(taskId) =>
              pullIntoNow({ taskId, column: 'now', position: 0, stop_session: false })
            }
          />
        )}
      </main>
      {/* After the page, so that the Swap dialog lies over it. */}
      {dialogs}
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

/**
 * What shows with Now empty: the top Next Task of `project`, to pull into Now, if it has one, and
 * the way back to the board. `project` is null when there are no Projects.
 */
function EmptyNow({
  project,
  nextTask,
  onPull,
}: {
  project: Project | null
  nextTask: Task | undefined
  onPull: (taskId: number) => void
}) {
  return (
    <div style={{ padding: '2rem', textAlign: 'center', overflowWrap: 'anywhere' }}>
      <p>Now is empty, so there is no Task to focus on.</p>
      {project && nextTask ? (
        <>
          <p>
            Top of Next in {project.name}: <strong>{nextTask.title}</strong>
          </p>
          <button onClick={() => onPull(nextTask.id)} style={{ marginRight: '0.5rem' }}>
            Pull into Now
          </button>
        </>
      ) : (
        <p>
          {project
            ? `${project.name} has nothing in Next to pull in.`
            : 'There is no Project to pull a Task from.'}
        </p>
      )}
      <button onClick={() => navigate(BOARD_PATH)}>Go to the board</button>
    </div>
  )
}
