import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError } from '../api/client'
import { QuickCapture } from '../ideas/QuickCapture'
import { useNarrowScreen, useTerminalBarRoom } from '../layout'
import { BOARD_PATH, navigate } from '../navigation'
import { useProjects } from '../projects/api'
import { rememberProject } from '../projects/lastProject'
import { sessionOffer, useTask } from '../tasks/api'
import { useContinueFreshBar } from '../tasks/ContinueFreshBar'
import { SessionError, StopSession } from '../tasks/SessionControls'
import { SessionStateMarker } from '../tasks/SessionStateMarker'
import { SessionsMenu } from '../tasks/SessionsMenu'
import { useSessionOpening } from '../tasks/useSessionOpening'
import { UsageReadout } from '../usage/UsageReadout'
import { useNotificationTap } from '../webPush/shownNotifications'
import { BarButton, BarTitle } from '../page'
import { hasNoSession, shouldOpenNewSession } from './status'
import { ReadOnlyToggle } from './ReadOnlyToggle'
import { TerminalPane } from './TerminalPane'
import type { ScreenHandle, Status } from './TerminalScreen'
import { useCloseConfirmation } from './useCloseConfirmation'
import { useKeyboardOpen } from './useKeyboardOpen'

/**
 * A Task's Terminal, filling the window, under a bar that says whose Session it is and how much
 * is used of its context and the plan limits, and offers what can be done meanwhile. There are no
 * keyboard shortcuts here: every key is Claude Code's. While the on-screen keyboard is open, the
 * bar slims to one line that only says whose Session it is, and that the Terminal is read-only if
 * it is. In the phone layout the bar is two rows: the controls as icons, then the Session state
 * and the usage figures in short. In the wide layout, what the bar has no room for goes before the
 * title is cut: the buttons' words, then the plan limits, then the model.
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
    dataUpdatedAt: taskUpdatedAt,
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
  const room = useTerminalBarRoom()
  const iconsOnly = narrow || room.iconsOnly
  const slim = useKeyboardOpen()
  // In the phone layout, unless slim, the Session state and usage get a row of their own.
  const twoLines = narrow && !slim
  const continueFresh = useContinueFreshBar(taskId)

  // The Task, if its Session is shown, for its state.
  const sessionTask = task?.has_session && !hasNoSession(status) ? task : undefined

  const withoutSession = existingTaskHasNoSession(status)
  // When the status became an ended one, for telling data read since from data that may be from
  // before. Noted just before the refetch, which cancels any read still on its way, so that what
  // is read after it is later. Each ending notes its own.
  const endedAt = useRef<number | null>(null)
  // What was last heard of the Task may be from before its Session ended.
  useEffect(() => {
    endedAt.current = withoutSession ? Date.now() : null
    if (withoutSession) void refetchTask()
  }, [withoutSession, refetchTask])

  // Whether the Task is this one, with no Session shown or waited for here. Asked to open its
  // Terminal then, it has been resumed elsewhere since, as far as whoever asks knows.
  const endedHere = (id: number) => id === taskId && withoutSession
  useNotificationTap((tappedId) => {
    if (endedHere(tappedId)) showOpened()
  })

  // A page left open on an ended Session picks up one its Task gets elsewhere. Not while this page
  // is opening one, which brings its own screen; it looks again once that is over.
  const hasSession = task?.has_session
  const waiting = opening.pending !== null
  useEffect(() => {
    if (
      shouldOpenNewSession({
        status,
        endedAt: endedAt.current,
        hasSession,
        updatedAt: taskUpdatedAt,
        opening: waiting,
      })
    )
      showOpened()
  }, [status, hasSession, taskUpdatedAt, waiting, showOpened])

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
      className="full-view"
      style={{ position: 'fixed', inset: 0, display: 'flex', flexDirection: 'column' }}
    >
      <header
        className="view-bar"
        data-layout={slim ? 'slim' : twoLines ? 'phone' : 'wide'}
        data-narrow={narrow || undefined}
        data-read-only={readOnly || undefined}
      >
        {/* Hidden rather than removed while slim. */}
        <div className="bar-start" hidden={slim}>
          <BarButton icon="arrowLeft" label="Back to board" narrow={iconsOnly} onClick={backToBoard} />
        </div>
        {/* The title beside the Session state, which in the phone layout is the first of the
            usage figures below. They take what the controls leave, so that the title is cut short
            before the controls wrap. */}
        <div className="bar-heading">
          {task && <BarTitle title={task.title} project={project} />}
          {!twoLines && sessionTask && (
            <span className="bar-state">
              <SessionStateMarker session={sessionTask} compact={narrow || room.shortState} />
            </span>
          )}
        </div>
        <div className="bar-controls">
          {!slim && !twoLines && (
            <UsageReadout
              taskId={taskId}
              limits={room.limits}
              withModel={room.model}
              contextFull={continueFresh.full}
              beside={continueFresh.control}
            />
          )}
          <ReadOnlyToggle
            readOnly={readOnly}
            disabled={status !== null}
            onChange={setReadOnly}
            warningOnly={slim}
            icon={iconsOnly}
          />
          {/* Hidden rather than removed while slim, so that they keep what they show. */}
          <div style={{ display: slim ? 'none' : 'contents' }}>
            {task && !hasNoSession(status) && (
              <StopSession
                taskId={taskId}
                title={task.title}
                agent={task.agent}
                onAnswered={focusScreen}
                icon={iconsOnly}
              />
            )}
            {/* Only once the Task's Project is known, as that is what capture starts from. */}
            <BarButton
              icon="lightbulb"
              label="Capture idea"
              narrow={iconsOnly}
              disabled={taskPending || projects.isPending}
              onClick={() => setCapturing(true)}
            />
            <SessionsMenu
              icon={iconsOnly}
              onClose={focusScreen}
              onOpenTerminal={(openedId) => {
                if (endedHere(openedId)) showOpened()
                else focusScreen()
              }}
            />
          </div>
        </div>
        {twoLines && (
          <UsageReadout
            taskId={taskId}
            compact
            leading={sessionTask && <SessionStateMarker session={sessionTask} compact />}
            contextFull={continueFresh.full}
            beside={continueFresh.control}
          />
        )}
      </header>
      {!slim && continueFresh.line}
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
