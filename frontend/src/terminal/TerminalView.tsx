import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError } from '../api/client'
import { QuickCapture } from '../ideas/QuickCapture'
import { useNarrowScreen } from '../layout'
import { BOARD_PATH, navigate } from '../navigation'
import { useProjects } from '../projects/api'
import { rememberProject } from '../projects/lastProject'
import { sessionOffer, useTask } from '../tasks/api'
import { SessionError, StopSession } from '../tasks/SessionControls'
import { SessionStateMarker } from '../tasks/SessionStateMarker'
import { SessionsMenu } from '../tasks/SessionsMenu'
import { useSessionOpening } from '../tasks/useSessionOpening'
import { UsageReadout } from '../usage/UsageReadout'
import { useNotificationTap } from '../webPush/shownNotifications'
import { hasNoSession } from './status'
import { READ_ONLY_COLOUR, ReadOnlyToggle } from './ReadOnlyToggle'
import { TerminalPane } from './TerminalPane'
import { BACKGROUND, type ScreenHandle, type Status } from './TerminalScreen'
import { useCloseConfirmation } from './useCloseConfirmation'
import { useKeyboardOpen } from './useKeyboardOpen'

/**
 * A Task's Terminal, filling the window, under a bar that says whose Session it is and how much
 * is used of its context and the plan limits, and offers what can be done meanwhile. There are no
 * keyboard shortcuts here: every key is Claude Code's. While the on-screen keyboard is open, the
 * bar slims to one line that only says whose Session it is, and that the Terminal is read-only if
 * it is.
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
  const narrow = useNarrowScreen()
  const slim = useKeyboardOpen()
  // In the phone layout, unless slim, the controls get a line of their own.
  const twoLines = narrow && !slim

  const withoutSession = existingTaskHasNoSession(status)
  // What was last heard of the Task may be from before its Session ended.
  useEffect(() => {
    if (withoutSession) void refetchTask()
  }, [withoutSession, refetchTask])

  // Whether the Task is this one, with no Session shown or waited for here. Asked to open its
  // Terminal then, it has been resumed elsewhere since, as far as whoever asks knows.
  const endedHere = (id: number) => id === taskId && withoutSession
  useNotificationTap((tappedId) => {
    if (endedHere(tappedId)) showOpened()
  })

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
          flexWrap: twoLines ? 'wrap' : undefined,
          alignItems: 'center',
          gap: narrow || slim ? '0.5rem' : '1rem',
          padding: slim ? '0.25rem 0.75rem' : narrow ? '0.5rem 0.75rem' : '0.5rem 1rem',
          borderBottom: `1px solid ${readOnly ? READ_ONLY_COLOUR : '#8884'}`,
          background: readOnly ? '#3a2a00' : undefined,
        }}
      >
        <button onClick={backToBoard} style={{ flexShrink: 0, display: slim ? 'none' : undefined }}>
          Back to board
        </button>
        {/* Title over Session state on two lines, otherwise beside it. Either way they take what
            the controls leave, so that the title is cut short before the controls wrap. */}
        <div
          style={{
            flex: '1 1 0',
            display: twoLines ? 'block' : 'flex',
            alignItems: 'center',
            gap: narrow || slim ? '0.5rem' : '1rem',
            minWidth: narrow || slim ? 0 : '16rem',
          }}
        >
          {task && (
            <h1
              title={task.title}
              style={{
                fontSize: '1rem',
                margin: 0,
                // Slim, it takes what is left, which puts the Session state at the end.
                flex: slim ? '1 1 0' : undefined,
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
          {task?.has_session && !hasNoSession(status) && (
            <span
              style={{
                display: twoLines ? 'block' : undefined,
                flexShrink: 0,
                whiteSpace: 'nowrap',
                fontSize: narrow || slim ? '0.85rem' : undefined,
              }}
            >
              <SessionStateMarker session={task} />
            </span>
          )}
        </div>
        <div
          style={{
            display: 'flex',
            flexWrap: 'wrap',
            justifyContent: twoLines ? 'space-between' : 'flex-end',
            alignItems: 'center',
            gap: narrow ? '0.5rem' : '1rem',
            marginLeft: 'auto',
            flexBasis: twoLines ? '100%' : undefined,
          }}
        >
          {/* In the phone layout, on a line of its own among the controls. */}
          {!slim && (
            <UsageReadout taskId={taskId} style={narrow ? { flexBasis: '100%' } : undefined} />
          )}
          <ReadOnlyToggle
            readOnly={readOnly}
            disabled={status !== null}
            onChange={setReadOnly}
            warningOnly={slim}
          />
          {/* Hidden rather than removed while slim, so that they keep what they show. */}
          <div style={{ display: slim ? 'none' : 'contents' }}>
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
                if (endedHere(openedId)) showOpened()
                else focusScreen()
              }}
            />
          </div>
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
          // A tapped Notification can bring a new screen during capture, which keeps the keys.
          shouldFocus={() => !capturing}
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
                data-variant="primary"
                disabled={opening.pending !== null}
                onClick={() => opening.onOpenSession(task, true)}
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
