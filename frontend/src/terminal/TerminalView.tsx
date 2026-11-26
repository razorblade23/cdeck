import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { ApiError } from '../api/client'
import { QuickCapture } from '../ideas/QuickCapture'
import { LAYERS } from '../layers'
import { BOARD_PATH, navigate } from '../navigation'
import { useProjects } from '../projects/api'
import { rememberProject } from '../projects/lastProject'
import { sessionOffer, useTask } from '../tasks/api'
import { SessionError, StopSession } from '../tasks/SessionControls'
import { SessionStateMarker } from '../tasks/SessionStateMarker'
import { SessionsMenu } from '../tasks/SessionsMenu'
import { useSessionOpening } from '../tasks/useSessionOpening'
import { BACKGROUND, TerminalScreen, type ScreenHandle, type Status } from './TerminalScreen'
import { useCloseConfirmation } from './useCloseConfirmation'

const READ_ONLY_COLOUR = '#ffbf00'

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
      <main style={{ position: 'relative', flex: 1, minHeight: 0, padding: 4 }}>
        <TerminalScreen
          key={opened}
          ref={screen}
          taskId={taskId}
          readOnly={readOnly}
          onStatus={setStatus}
        />
        {status && (
          <Notice status={status}>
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
          </Notice>
        )}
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
    <div
      style={{
        display: 'flex',
        flexWrap: 'wrap',
        justifyContent: 'flex-end',
        gap: '0 1rem',
        whiteSpace: 'nowrap',
      }}
    >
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

/**
 * Whether there is no Session to show or wait for: it is known to be over, there never was one, or
 * there is no such Task.
 */
function hasNoSession(status: Status | null): boolean {
  return status !== null && status.kind !== 'reconnecting'
}

/** The same, of a Task that exists as far as the server said. */
function existingTaskHasNoSession(status: Status | null): boolean {
  return hasNoSession(status) && status?.kind !== 'task_not_found'
}

/** Why the Terminal is not showing the Session live, with what can be done about it. */
function Notice({ status, children }: { status: Status; children: ReactNode }) {
  return (
    <div
      style={{
        position: 'absolute',
        top: '1rem',
        left: '50%',
        transform: 'translateX(-50%)',
        zIndex: LAYERS.terminalNotice,
        width: 'max-content',
        maxWidth: '90%',
        maxHeight: '80%',
        overflow: 'auto',
        overflowWrap: 'anywhere',
        textAlign: 'center',
        background: '#222222',
        border: '1px solid #8886',
        borderRadius: 6,
        padding: '0.75rem 1.5rem',
      }}
    >
      <div role="status" style={{ marginBottom: '0.5rem' }}>
        {describe(status).map((line) => (
          <p key={line} style={{ margin: 0 }}>
            {line}
          </p>
        ))}
      </div>
      {children}
    </div>
  )
}

function describe(status: Status): string[] {
  switch (status.kind) {
    case 'ended':
      return ['Session ended.']
    case 'no_session':
      return ['This Task has no live Session.']
    case 'task_not_found':
      return ['This Task does not exist.']
    case 'reconnecting':
      return status.why === undefined ? ['Reconnecting…'] : [status.why, 'Reconnecting…']
  }
}
