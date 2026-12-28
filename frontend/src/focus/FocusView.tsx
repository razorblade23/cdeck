import { useRef, useState, type CSSProperties } from 'react'
import { flushSync } from 'react-dom'
import { QuickCapture } from '../ideas/QuickCapture'
import { useNarrowScreen, useTightFocusBar } from '../layout'
import { BOARD_PATH, navigate } from '../navigation'
import { useProjects, type Project } from '../projects/api'
import { pickProject, readLastProjectId } from '../projects/lastProject'
import { mayLeave } from '../leaveGuard'
import { useShortcut } from '../shortcuts'
import {
  useFocusBoard,
  useMoveTask,
  type NowTask,
  type Task,
  type TaskMove,
} from '../tasks/api'
import { useContinueFreshBar } from '../tasks/ContinueFreshBar'
import { useNoteDrafts } from '../tasks/noteDrafts'
import { SessionsMenu } from '../tasks/SessionsMenu'
import { SessionStateMarker } from '../tasks/SessionStateMarker'
import { useSessionOpening } from '../tasks/useSessionOpening'
import type { ScreenHandle } from '../terminal/TerminalScreen'
import { useKeyboardOpen } from '../terminal/useKeyboardOpen'
import { Icon } from '../icons'
import { IconButton } from '../IconButton'
import { BarButton } from '../page'
import { UsageReadout } from '../usage/UsageReadout'
import { CurrentTask } from './CurrentTask'
import { mayShowTask } from './leaving'

/**
 * The Focus view, filling the window: only the current Task, which is the top one in Now unless you
 * switch to the next one. The switch lasts while that Task stays in Now and is not kept, so a
 * reload shows the top of Now again. With Now empty, it offers the top Next Task of the Project
 * last viewed. Its bar also captures Ideas, counts the other Sessions waiting on you, and says how
 * much is used of the current Task's context and the plan limits. Of the single-key shortcuts only
 * `i`, for quick capture, applies here, and not while typing, as in the Terminal. While the
 * on-screen keyboard is open for that Terminal, the bar and any messages about moves and Sessions
 * are hidden. In the phone layout the bar is one row: the usage figures in short, led by the
 * current Task's Session state, between the way back and the controls as icons, with one that
 * switches to the next Task in Now if there is one.
 */
export function FocusView() {
  const projects = useProjects()
  // Read once: another tab changing its board's Project must change nothing here.
  const [lastProjectId] = useState(readLastProjectId)
  const project = pickProject(projects.data ?? [], lastProjectId)
  const board = useFocusBoard(project?.id ?? null)
  const [switchedToId, setSwitchedToId] = useState<number | null>(null)
  // Here, not with the buttons: the Task moves on screen at once, which unmounts them.
  const finish = useMoveTask(project?.id ?? null)
  const pull = useMoveTask(project?.id ?? null)
  // Only for its asking for Swaps: it opens no Session.
  const { handleRefusal, isAsked, dialogs } = useSessionOpening()
  const noteDrafts = useNoteDrafts()
  // The Task the user has asked to see and not yet been shown: on entering, whichever comes first.
  const [askedFor, setAskedFor] = useState<number | 'first' | null>('first')

  // Without a Project there is no board to read, and nothing can be in Now.
  const now = project ? (board.data?.now ?? []) : []
  const current = now.find((t) => t.id === switchedToId) ?? now[0]
  // The one after the current Task, which the phone layout's single button switches to.
  const other = current && now.length > 1 ? now[(now.indexOf(current) + 1) % now.length] : undefined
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
  const currentId = current?.id
  // What is on screen, and whether the user asked for it, in which case its Terminal takes the
  // keys. A Task that arrives by a change made elsewhere does not.
  const [shown, setShown] = useState<{ id: number | undefined | null; takesKeys: boolean }>({
    id: null, // nothing yet
    takesKeys: false,
  })
  if (!loading && !unloaded && !pulling && currentId !== shown.id) {
    const takesKeys = askedFor === 'first' || (askedFor !== null && askedFor === currentId)
    setShown({ id: currentId, takesKeys })
    setAskedFor(null)
  }
  // A full Now is not shown as an error: it asks for a Swap instead.
  const moveError = [finish.error, pull.error].find(
    (error) => error && !isAsked(error),
  )

  function pullIntoNow(move: TaskMove & { taskId: number }) {
    setAskedFor(move.taskId)
    pull.mutate(move, {
      onError: (error) => {
        setAskedFor(null)
        handleRefusal(error, (more) => pullIntoNow({ ...move, ...more }))
      },
    })
  }

  const [capturing, setCapturing] = useState(false)
  // Only once the Projects and the current Task are known, as capture starts from its Project.
  const canCapture = !loading && projects.data !== undefined
  useShortcut('i', () => setCapturing(true), canCapture)
  const screen = useRef<ScreenHandle>(null)
  const narrow = useNarrowScreen()
  const tight = useTightFocusBar()
  const iconsOnly = narrow || tight
  const keyboardOpen = useKeyboardOpen()
  const continueFresh = useContinueFreshBar(current?.id)
  // Of the messages about moves and Sessions, above the current Task.
  const alertStyle: CSSProperties = {
    display: keyboardOpen ? 'none' : undefined,
    overflowWrap: 'anywhere',
    margin: 0,
    padding: '0.5rem 1rem 0',
  }
  // After a visit to the bar or to capture, so that the next key goes to Claude Code again.
  const focusScreen = () => screen.current?.focus()

  function closeCapture() {
    // At once, as nothing in the Terminal can take focus while capture is open.
    flushSync(() => setCapturing(false))
    focusScreen()
  }

  function switchTo(taskId: number) {
    if (!mayShowTask(taskId, currentId)) return
    if (taskId !== currentId) setAskedFor(taskId)
    setSwitchedToId(taskId)
  }

  /** `answers`: those given to its refusals so far, each kept as the next is asked. */
  function finishCurrent(taskId: number, stopSession: boolean, answers: Partial<TaskMove> = {}) {
    // The Task that takes its place is one the user has asked for.
    setAskedFor(now.find((t) => t.id !== taskId)?.id ?? null)
    finish.mutate(
      {
        taskId,
        column: 'done',
        position: 0,
        stop_session: stopSession,
        ...answers,
      },
      {
        onError: (error) => {
          // Refused, so the Task stays: it is no longer one the user is moving on from.
          setAskedFor(null)
          handleRefusal(error, (more) =>
            finishCurrent(taskId, stopSession, { ...answers, ...more }),
          )
        },
      },
    )
  }

  /** The Session of a Task in Now is shown here, switching to that Task if need be. */
  function showInPlace(taskId: number) {
    if (!now.some((t) => t.id === taskId)) return false
    // Picking the current Task is no switch: the top of Now is still what is followed.
    if (taskId !== current?.id) switchTo(taskId)
    return true
  }

  return (
    <div
      className="full-view"
      style={{ position: 'fixed', inset: 0, display: 'flex', flexDirection: 'column' }}
    >
      <header
        className="view-bar focus-bar"
        data-layout={narrow ? 'phone' : 'wide'}
        hidden={keyboardOpen}
      >
        <BarButton
          icon="arrowLeft"
          label="Back to board"
          narrow={iconsOnly}
          onClick={() => navigate(BOARD_PATH)}
        />
        {!narrow && current && now.length > 1 && (
          <TaskSwitcher tasks={now} currentId={current.id} onSwitch={switchTo} />
        )}
        <UsageReadout
          taskId={current?.id}
          compact={narrow}
          contextFull={continueFresh.full}
          beside={continueFresh.control}
          leading={
            narrow && current?.has_session ? (
              <SessionStateMarker session={current} compact />
            ) : undefined
          }
        />
        {narrow && current && other && (
          <IconButton
            icon="swap"
            label="Switch Task"
            detail={`${other.project_name} · ${other.title}`}
            onClick={() => switchTo(other.id)}
          />
        )}
        <div className="bar-controls">
          <BarButton
            icon="lightbulb"
            label="Capture idea"
            narrow={iconsOnly}
            disabled={!canCapture}
            onClick={() => setCapturing(true)}
          />
          <SessionsMenu
            icon={iconsOnly}
            showInPlace={showInPlace}
            onClose={focusScreen}
            onOpenTerminal={focusScreen}
          />
        </div>
      </header>
      {!keyboardOpen && continueFresh.line}
      {/* Inert during capture, so that a Terminal appearing meanwhile, as after a Start, doesn't
          take the typing. */}
      <main
        inert={capturing}
        style={{ flex: 1, minHeight: 0, display: 'flex', flexDirection: 'column' }}
      >
        {moveError && (
          <p role="alert" style={alertStyle}>
            Could not move the Task: {moveError.message}
          </p>
        )}
        {loading ? (
          <p className="focus-status loading-line">Loading…</p>
        ) : unloaded ? (
          <p role="alert" className="focus-status">
            {projects.data ? 'Could not load the current Task.' : 'Backend unreachable.'}
          </p>
        ) : pulling ? (
          <p className="focus-status loading-line">Pulling into Now…</p>
        ) : current ? (
          <>
            {board.data?.sessions_error && (
              <p role="alert" style={alertStyle}>
                Sessions are unavailable: {board.data.sessions_error}
              </p>
            )}
            {/* Its own for each Task: a refusal or a Terminal never carries over. */}
            <CurrentTask
              key={current.id}
              task={current}
              readAt={board.dataUpdatedAt}
              screen={screen}
              takesKeys={shown.takesKeys}
              noteDrafts={noteDrafts}
              finishDisabled={finish.isPending}
              onFinish={(stopSession) => {
                // Asked here, once: `finishCurrent` calls itself again after each refusal.
                if (mayLeave()) finishCurrent(current.id, stopSession)
              }}
            />
          </>
        ) : board.isPlaceholderData ? (
          // The board at hand is still another Project's, whose Next is not the one to offer.
          <p className="focus-status loading-line">Loading…</p>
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

/** Switches between the Tasks in Now, as a segmented switch. */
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
    <div role="group" aria-label="Tasks in Now" className="task-switcher">
      {tasks.map((task) => (
        <button
          key={task.id}
          aria-pressed={task.id === currentId}
          title={`${task.project_name} · ${task.title}`}
          onClick={() => onSwitch(task.id)}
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
    <div className="empty-now">
      <span className="empty-now-icon">
        <Icon name="target" />
      </span>
      <p className="empty-now-title">Now is empty, so there is no Task to focus on.</p>
      {project && nextTask ? (
        <p className="empty-now-next">
          Top of Next in {project.name}: <strong>{nextTask.title}</strong>
        </p>
      ) : (
        <p className="empty-now-next">
          {project
            ? `${project.name} has nothing in Next to pull in.`
            : 'There is no Project to pull a Task from.'}
        </p>
      )}
      <div className="empty-now-actions">
        {project && nextTask && (
          <button data-variant="primary" onClick={() => onPull(nextTask.id)}>
            <Icon name="play" />
            Pull into Now
          </button>
        )}
        <button onClick={() => navigate(BOARD_PATH)}>Go to the board</button>
      </div>
    </div>
  )
}
