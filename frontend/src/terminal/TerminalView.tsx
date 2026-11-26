import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError } from '../api/client'
import { QuickCapture } from '../ideas/QuickCapture'
import { BOARD_PATH, navigate } from '../navigation'
import { useProjects } from '../projects/api'
import { rememberProject } from '../projects/lastProject'
import { sessionOffer, useTask } from '../tasks/api'
import { SessionError, StopSession } from '../tasks/SessionControls'
import { SessionStateMarker } from '../tasks/SessionStateMarker'
import { SessionsMenu } from '../tasks/SessionsMenu'
import { useSessionOpening } from '../tasks/useSessionOpening'
import { hasNoSession } from './status'
import { READ_ONLY_COLOUR, ReadOnlyToggle } from './ReadOnlyToggle'
import { TerminalPane } from './TerminalPane'
import { BACKGROUND, type ScreenHandle, type Status } from './TerminalScreen'
import { useCloseConfirmation } from './useCloseConfirmation'

/**
 * A Task's Terminal, filling the window, under a bar that says whose Session it is and offers what
 * can be done meanwhile. There are no keyboard shortcuts here: every key is Claude Code's.
 */
export function TerminalView({ taskId }: { taskId: number }) {
  const [status, setStatus] = useState<Status | null>(null)
  const [readOnly, setReadOnly] = useState(false) // not kept: a reload is interactive again
  // Counts the Sessions opened from here, each of which gets a screen of its own.
  const [opened, setOpened] = useState(0)
  const [capturing, setCapturing] = useState(false)
  const screen = useRef<ScreenHandle>(null)
  const {
    data: task,
    error: taskError,
    isPending: taskPending,
    refetch: refetchTask,
  } = useTask(taskId)
  const projects = useProjects()
  const project = projects.data?.find((p) => p.id === task?.project_id)
  const showOpened = useCallback(() => {
    setStatus(null)
    setOpened((count) => count + 1)
  }, [])
  const { opening, dialogs, refusal } = useSessionOpening(showOpened)
  useCloseConfirmation(!hasNoSession(status))

  const withoutSession = existingTaskHasNoSession(status)
  // What was last heard of the Task may be from before its Session ended.
  useEffect(() => {
    if (withoutSession) void refetchTask()
  }, [withoutSession, refetchTask])

  // The server's rules for opening a Session, as a Card follows them. A deleted Task leaves the
  // data last read of it.
  const deleted = taskError instanceof ApiError && taskError.status === 404
  const openable =
    withoutSession && !deleted && task !== undefined && sessionOffer(task) !== null && !!project
  const resumable = openable && sessionOffer(task) === 'resume' && !task.has_session
  const resuming = opening.pending?.resume === true

  // After a visit to the bar, so that the next key goes to Claude Code again, rather than pressing
  // the bar's button once more.
  const focusScreen = () => screen.current?.focus()

  function closeCapture() {
    setCapturing(false)
    focusScreen()
  }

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
              minWidth: '8rem',
              flexShrink: 1000, // the title gives way before the controls wrap
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              whiteSpace: 'nowrap',
            }}
          >
            {project && <span style={{ fontWeight: 'normal' }}>{project.name} · </span>}
            {task.title}
          </h1>
        )}
        {task?.has_session && !hasNoSession(status) && (
          <span style={{ flexShrink: 0, whiteSpace: 'nowrap' }}>
            <SessionStateMarker session={task} />
          </span>
        )}
        <div
          style={{
            display: 'flex',
            flexWrap: 'wrap',
            justifyContent: 'flex-end',
            alignItems: 'center',
            gap: '1rem',
            marginLeft: 'auto',
          }}
        >
          <ReadOnlyToggle readOnly={readOnly} disabled={status !== null} onChange={setReadOnly} />
          {task && !hasNoSession(status) && (
            <StopSession taskId={taskId} title={task.title} onAnswered={focusScreen} />
          )}
          {/* Only once the Task's Project is known, as that is what capture starts from. */}
          <button disabled={taskPending || projects.isPending} onClick={() => setCapturing(true)}>
            Capture idea
          </button>
          <SessionsMenu
            onClose={focusScreen}
            onOpenTerminal={(openedId) => {
              // This Task's Session, resumed elsewhere since it ended here.
              if (openedId === taskId && withoutSession) showOpened()
              else focusScreen()
            }}
          />
        </div>
      </header>
      <main style={{ flex: 1, minHeight: 0, display: 'flex', flexDirection: 'column' }}>
        <TerminalPane
          screenKey={opened}
          ref={screen}
          taskId={taskId}
          readOnly={readOnly}
          status={status}
          onStatus={setStatus}
        >
          {refusal && (
            <SessionError
              error={refusal.error}
              onStartFresh={openable ? refusal.onStartFresh : undefined}
            />
          )}
          <div style={{ display: 'flex', justifyContent: 'center', gap: 8 }}>
            {resumable && (
              <button
                disabled={opening.pending !== null}
                onClick={() => opening.onOpenSession(taskId, true)}
              >
                {resuming ? 'Resuming…' : 'Resume'}
              </button>
            )}
            {openable && opening.pending?.resume === false && <span>Starting…</span>}
            <button onClick={backToBoard}>Go to the board</button>
          </div>
        </TerminalPane>
      </main>
      {dialogs}
      {capturing && (
        <QuickCapture
          projects={projects.data ?? []}
          defaultProjectId={project?.id ?? null}
          onClose={closeCapture}
        />
      )}
    </div>
  )
}

/** The same, of a Task that exists as far as the server said. */
function existingTaskHasNoSession(status: Status | null): boolean {
  return hasNoSession(status) && status?.kind !== 'task_not_found'
}
