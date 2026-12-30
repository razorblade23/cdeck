import { useCallback, useState, type RefObject } from 'react'
import { Markdown } from '../markdown/Markdown'
import { useNarrowScreen } from '../layout'
import { useProjectRepo } from '../projects/api'
import { useRefetchBoards, type NowTask } from '../tasks/api'
import { Timeline } from '../tasks/Timeline'
import type { ScreenHandle } from '../terminal/TerminalScreen'
import { HandoffNoteSection } from '../tasks/HandoffNote'
import type { NoteDrafts } from '../tasks/noteDrafts'
import { SessionControls, SessionError } from '../tasks/SessionControls'
import { SessionStateMarker } from '../tasks/SessionStateMarker'
import { StopOnDoneDialog } from '../tasks/StopOnDoneDialog'
import { useSessionOpening } from '../tasks/useSessionOpening'
import { useKeyboardOpen } from '../terminal/useKeyboardOpen'
import { Icon } from '../icons'
import { IconButton } from '../IconButton'
import { ProjectTag } from '../page'
import { TaskNumber } from '../tasks/TaskNumber'
import { FocusTerminal } from './FocusTerminal'
import { mayToggleDetails } from './leaving'

type Props = {
  task: NowTask
  /** When `task` was read from the server. */
  readAt: number
  /** Move the Task to Done, stopping its Session or leaving it running. */
  onFinish: (stopSession: boolean) => void
  /** While a move to Done is under way. */
  finishDisabled: boolean
  /** Given the Terminal's handle. */
  screen: RefObject<ScreenHandle | null>
  /** Whether, as this appears, the user has asked to see the Task, so its Terminal takes the keys. */
  takesKeys: boolean
  noteDrafts: NoteDrafts
}

/**
 * The current Task: its title and Project, its Session state, its Handoff note and, behind a
 * toggle, its body, Issue link and timeline of Notes and Comments, with the Done button. Below them is the live Session's
 * Terminal, or else the buttons that Start or Resume one. A Terminal takes the keys if it comes
 * with this on the user's asking, or of a Start or Resume asked for here, and never otherwise.
 *
 * With a live Session, in the phone layout the title row is one row of icons, with the title cut to
 * one line under its Project's name and no Session state, as the bar above has it, and the Handoff
 * note is behind the toggle too. While the on-screen keyboard is open, only the title and Session
 * state are left above the Terminal's own part.
 */
export function CurrentTask({
  task,
  readAt,
  screen,
  takesKeys,
  noteDrafts,
  onFinish,
  finishDisabled,
}: Props) {
  const [detailsOpen, setDetailsOpen] = useState(false)
  const [askingStop, setAskingStop] = useState(false)
  // Whether the user has asked for the Terminal: the one this comes with, or one of a Session
  // opened from here. Once it has gone, no longer.
  const [askedFor, setAskedFor] = useState(takesKeys && task.has_session === true)
  // A Session opened from here shows by itself, once the board says it is live.
  const { opening, dialogs, refusal } = useSessionOpening(() => setAskedFor(true))
  const { live, onOver } = useLiveSession(task.has_session, readAt)
  const [wasLive, setWasLive] = useState(live)
  if (live !== wasLive) {
    setWasLive(live)
    if (!live) setAskedFor(false)
  }

  const narrow = useNarrowScreen()
  const keyboardOpen = useKeyboardOpen()
  const slim = live && keyboardOpen
  // The title on one line, to leave the Terminal the room.
  const oneLine = slim || (live && narrow)
  const noteHidden = slim || (live && narrow && !detailsOpen)
  // The phone layout's row of icons.
  const iconRow = oneLine && !slim
  // Where the Terminal puts its controls in the phone layout, once that has been made.
  const [controlsSlot, setControlsSlot] = useState<HTMLElement | null>(null)

  function toggleDetails() {
    if (mayToggleDetails(detailsOpen)) setDetailsOpen(!detailsOpen)
  }

  function cancelDone() {
    setAskingStop(false)
    screen.current?.focus() // so that the next key goes to Claude Code again
  }

  return (
    <>
      <div
        className="task-title-row"
        data-layout={slim ? 'slim' : oneLine ? 'one-line' : 'full'}
        data-narrow={narrow || undefined}
      >
        <h1
          title={
            oneLine
              ? task.parent_title
                ? `${task.title} (under ${task.parent_title})`
                : task.title
              : undefined
          }
        >
          <ProjectTag projectId={task.project_id} name={task.project_name} />
          <span className="sr-only"> · </span>
          <TaskNumber number={task.number} />
          <span className="task-title-text">{task.title}</span>
          {task.parent_title && !oneLine && (
            <small className="task-under"> · Under {task.parent_title}</small>
          )}
        </h1>
        {/* Not in the row of icons, which has it in the bar above. */}
        {live && task.has_session && !iconRow && (
          <SessionStateMarker session={task} compact={narrow} />
        )}
        <div className="task-title-actions" hidden={slim}>
          {iconRow ? (
            <IconButton
              icon="chevronDown"
              label={detailsOpen ? 'Hide details' : 'Show details'}
              expanded={detailsOpen}
              onClick={toggleDetails}
            />
          ) : (
            <button
              className="details-toggle"
              aria-expanded={detailsOpen}
              onClick={toggleDetails}
            >
              <Icon name="chevronDown" className="details-chevron" />
              {detailsOpen ? 'Hide details' : 'Show details'}
            </button>
          )}
          {/* With a live Session, asked before the move is made, as on the board. */}
          {iconRow ? (
            <IconButton
              icon="check"
              label="Done"
              disabled={finishDisabled}
              onClick={() => (task.has_session ? setAskingStop(true) : onFinish(false))}
            />
          ) : (
            <button
              className="done-button"
              disabled={finishDisabled}
              onClick={() => (task.has_session ? setAskingStop(true) : onFinish(false))}
            >
              <Icon name="check" />
              Done
            </button>
          )}
        </div>
        {/* The Terminal's own controls, in the phone layout: after the rest, and kept while slim
            for the read-only warning. */}
        {live && narrow && <div ref={setControlsSlot} style={{ display: 'contents' }} />}
      </div>
      {/* In the same place with and without a Terminal, so that a draft of the note outlives the
          Session. Above a Terminal it takes only part of the window, and while it is not wanted
          there it is hidden rather than removed. */}
      <div
        className="task-notes"
        style={{
          display: noteHidden ? 'none' : 'grid',
          overflowY: 'auto',
          flexShrink: live ? 0 : 1,
          // More in the phone layout, where it shows only on asking.
          maxHeight: live ? (narrow ? '50%' : '35%') : undefined,
        }}
      >
        <HandoffNoteSection task={task} drafts={noteDrafts} />
        {detailsOpen && <Details task={task} />}
      </div>
      {live ? (
        <FocusTerminal
          task={task}
          screen={screen}
          takesKeys={askedFor || opening.pending !== null}
          onOver={onOver}
          controlsSlot={controlsSlot}
        />
      ) : (
        <div className="focus-start">
          {/* A Session known to be over is no longer offered, even before the board says so. */}
          {task.has_session !== true && <SessionControls task={task} opening={opening} />}
          {refusal && <SessionError {...refusal} />}
        </div>
      )}
      {dialogs}
      {askingStop && (
        <StopOnDoneDialog
          title={task.title}
          agent={task.agent}
          onCancel={cancelDone}
          onConfirm={(stopSession) => {
            setAskingStop(false)
            onFinish(stopSession)
          }}
        />
      )}
    </>
  )
}

/**
 * Whether to show the Task's Terminal. While the Sessions can't be queried, what was last known
 * stands, so that a Terminal stays. `onOver` says that the Terminal has found its Session over:
 * it goes at once, and the board is read again, which alone can bring one back.
 */
function useLiveSession(hasSession: boolean | null, readAt: number) {
  const [known, setKnown] = useState(hasSession === true)
  if (hasSession !== null && hasSession !== known) setKnown(hasSession)
  const [overAt, setOverAt] = useState<number | null>(null)
  const refetchBoards = useRefetchBoards()
  const onOver = useCallback(() => {
    setOverAt(Date.now())
    refetchBoards()
  }, [refetchBoards])
  return { live: (hasSession ?? known) && (overAt === null || readAt > overAt), onOver }
}

function Details({ task }: { task: NowTask }) {
  const repo = useProjectRepo(task.project_id)
  return (
    <section
      aria-label="Task details"
      style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr)', gap: '0.5rem' }}
    >
      {task.issue_url && (
        <a
          href={task.issue_url}
          target="_blank"
          rel="noreferrer"
          style={{ justifySelf: 'start' }}
        >
          Issue #{task.issue_number} on GitHub
        </a>
      )}
      {task.body ? (
        <Markdown
          projectId={task.project_id}
          text={task.body}
          baseUrl={task.issue_url ?? undefined}
          repo={repo}
        />
      ) : (
        <p style={{ margin: 0 }}>
          <em>This Task has no body.</em>
        </p>
      )}
      <Timeline
        taskId={task.id}
        column={task.column}
        projectId={task.project_id}
        issueNumber={task.issue_number}
        issueUrl={task.issue_url}
        repo={repo}
      />
    </section>
  )
}
