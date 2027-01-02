import {
  Fragment,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type CSSProperties,
  type FormEvent,
  type ReactNode,
  type RefObject,
} from 'react'
import { flushSync } from 'react-dom'
import { useAgentName } from '../agents/api'
import { IconButton } from '../IconButton'
import { Icon } from '../icons'
import { LAYERS } from '../layers'
import { Markdown } from '../markdown/Markdown'
import { usePanelPlacement, usePanes } from '../layout'
import type { PanelPlacement } from '../panes'
import { useProjectColourStyle, useProjects } from '../projects/api'
import {
  notesComingBack,
  unfinishedWorkRefusal,
  useDeleteTask,
  useLinkTask,
  useRemoveWorktree,
  useUpdateTask,
  type Task,
} from './api'
import { Timeline } from './Timeline'
import { ClampedBody } from './ClampedBody'
import { comingBackSentence } from './comingBack'
import { ContinueFresh } from './ContinueFresh'
import { CopyableText } from './CopyableText'
import { FoldRow } from './Fold'
import { HandoffNoteSection } from './HandoffNote'
import { ChildTasksSection, ParentTaskRow } from './ChildTasksSection'
import { IntakeActions, IntakeOutcome } from './IntakeActions'
import { IssueStillOpen } from './IssueStillOpen'
import { DeleteParentDialog } from './DeleteParentDialog'
import { BlockersSection } from './BlockersSection'
import { ClaimSection } from './ClaimSection'
import { ClosedBySuggestion } from './ClosedBySuggestion'
import { LabelsSection } from './LabelsSection'
import { PrioritySection } from './PrioritySection'
import { MoveButton, type Moving } from './MoveButton'
import type { NoteDrafts } from './noteDrafts'
import { changedText, saveThenUpload, type TaskText } from './panelParts'
import { PublishAsIssue } from './PublishAsIssue'
import { PullRequestSection } from './PullRequestSection'
import { askingAboutRuns, deleteQuestion, queuedRunsRefusal } from './queuedRuns'
import { useRunsConfirmation } from './useRunsConfirmation'
import { StateMarkers } from './StateMarkers'
import { TaskPath } from './TaskPath'
import { SessionControls, type Opening } from './SessionControls'
import { ChosenFiles, FailedActions, FileButton, UploadOutcome } from './taskFiles'
import { useReportUnsaved, type UnsavedText } from './unsavedText'
import { useTakeOn } from './useTakeOn'
import { useTaskFiles } from './useTaskFiles'

type Props = {
  task: Task
  /** Whether another Task is being read to take this one's place: this one can't be used. */
  loadingAnother: boolean
  /** Why the Task last asked for could not be opened in place of this one. */
  openFailure: string | null
  onClose: () => void
  /** A press of Take on was accepted. */
  onTakenOn: () => void
  /** The Task has been deleted here, with whatever was typed in it. */
  onDeleted: () => void
  opening: Opening
  moving: Moving
  noteDrafts: NoteDrafts
  /** Told while its title and body or a Note has text that is not saved. */
  reportUnsaved: UnsavedText['report']
  /** Open another Task, such as a parent or a Child Task, in the panel. */
  onOpenTask: (taskId: number) => void
  /** Messages of the board about this Task, or that the panel hides, under its actions. */
  alerts?: ReactNode
}

const OVER_BOARD: CSSProperties = {
  position: 'fixed',
  top: 0,
  right: 0,
  bottom: 0,
  width: '22rem',
  maxWidth: '100%',
  zIndex: LAYERS.overBoardPanel,
  overflowY: 'auto',
  overflowX: 'hidden',
  overscrollBehavior: 'contain',
  overflowWrap: 'anywhere',
}

const FULL_SCREEN: CSSProperties = {
  position: 'fixed',
  inset: 0,
  zIndex: LAYERS.taskPanel,
  overflowY: 'auto',
  overflowX: 'hidden',
  overscrollBehavior: 'contain',
  overflowWrap: 'anywhere',
}

/** In the page, in place of the board: the page scrolls, and index.css lays it out. */
const IN_PAGE: CSSProperties = { overflowWrap: 'anywhere' }

const PLACEMENT_STYLES: Record<PanelPlacement, CSSProperties> = {
  full: FULL_SCREEN,
  over: OVER_BOARD,
  page: IN_PAGE,
}

// The Pull request section: as what the Worktree's row keeps in view, or as a row of its own.
const UNDER_WORKTREE: CSSProperties = { margin: '0.125rem 0 0.625rem' }
const IN_ITS_PLACE: CSSProperties = { borderTop: '1px solid var(--line)', padding: '0.625rem 0' }

/** The parts of the panel under its top row, in the order of one column. */
type Part =
  | 'head'
  | 'actions'
  | 'body'
  | 'children'
  | 'rows'
  | 'handoff'
  | 'timeline'
  | 'publish'
  | 'link'
  | 'delete'

const ONE_COLUMN: Part[] = [
  'head',
  'actions',
  'body',
  'children',
  'rows',
  'handoff',
  'timeline',
  'publish',
  'link',
  'delete',
]
/** The parts of the side column, the actions and the rows, come before those of the wide one. */
const TWO_COLUMNS: Part[] = [
  'head',
  'actions',
  'rows',
  ...ONE_COLUMN.filter((part) => !['head', 'actions', 'rows'].includes(part)),
]

/**
 * All there is to one Task. The path to the Task and Close, its title and its state markers, on a
 * tint of the Project's colour, and Start or Resume with Move. Then its body, shortened, and
 * its Child Tasks; its Priority, parent, blockers, Labels and Worktree as rows that fold; its Handoff note and
 * the timeline of its Notes and its Issue's Comments; and Delete at the end.
 *
 * A Local Task's title and body are edited in one form, opened with Edit. A Linked Task's come from
 * its Issue, so they are read-only. In the phone layout the panel fills the window and scrolls.
 * From 601 to 900 px it lies over the board's right edge. Above that it is a page in place of the
 * board, with the actions and the folded rows in a column of their own from 1200 px. The path and
 * Close always stay at the top. While another Task is read to take this one's place, all but Close
 * is inert. What is folded is not remembered from one opening to the next.
 */
export function TaskPanel({
  task,
  loadingAnother,
  openFailure,
  onClose,
  onTakenOn,
  onDeleted,
  opening,
  moving,
  noteDrafts,
  reportUnsaved,
  onOpenTask,
  alerts,
}: Props) {
  const placement = usePanelPlacement()
  const twoColumns = usePanes() === 3
  const remove = useDeleteTask(task.id)
  const runs = useRunsConfirmation()
  const [editing, setEditing] = useState(false)
  const titleRow = useRef<HTMLDivElement>(null)
  // The question about a Parent Task's Child Tasks, while it is being asked.
  const [askingChildren, setAskingChildren] = useState<{
    question: string
    comingBack: { keep: string; delete: string }
  } | null>(null)
  // While the Notes a deletion would bring back are read, and why they could not be.
  const [askingNotes, setAskingNotes] = useState(false)
  const [notesError, setNotesError] = useState<string | null>(null)
  const linked = task.issue_number !== null
  const agent = useAgentName(task.agent)
  const project = useProjects().data?.find((p) => p.id === task.project_id)
  const projectColour = useProjectColourStyle(task.project_id)
  const canLink = !linked && Boolean(project?.github_repo)
  const { panel, top } = useScrollPadding(placement === 'page')
  useKeptFocus(panel, loadingAnother)

  const take = useTakeOn(task)
  // What you are shown of a Task in Intake is the text you would take it on by.
  const shownTitle = take.approved?.title ?? task.title
  const shownBody = take.approved ? take.approved.body : task.body
  // Pinned at the foot of the phone's panel, within thumb reach.
  const pinned = take.inIntake && placement === 'full'
  const intakeActions = take.inIntake && (
    <IntakeActions
      task={task}
      take={take}
      onOpenTask={onOpenTask}
      onRead={() => titleRow.current?.querySelector('h2')?.focus()}
      onTakenOn={onTakenOn}
    />
  )

  function closeEditor() {
    take.reread() // your own edit is read already
    flushSync(() => setEditing(false))
    titleRow.current?.querySelector('button')?.focus()
  }

  async function confirmDelete() {
    setAskingNotes(true)
    setNotesError(null)
    let comingBack
    try {
      const found = await notesComingBack(task.id)
      comingBack = {
        keep: comingBackSentence(found.keep),
        delete: comingBackSentence(found.delete),
      }
    } catch (error) {
      setNotesError(`Could not check which Notes would be current again: ${(error as Error).message}`)
      return
    } finally {
      setAskingNotes(false)
    }
    const dismissal = linked
      ? ` Issue #${task.issue_number} will be dismissed: Sync will not bring it back.`
      : ''
    const running = task.has_session === true
    const stopping = running ? ` Its Session will be stopped, which ends ${agent}.` : ''
    const asked = `Delete "${task.title}"?${stopping}${dismissal}`
    // A Parent Task asks what becomes of its Child Tasks in the same breath.
    if (task.children.length > 0) {
      setAskingChildren({ question: `${asked} This cannot be undone.`, comingBack })
      return
    }
    const question = `${asked}${comingBack.keep} This cannot be undone.`
    // Confirmed only if warned: a Session not known of here makes the delete be refused.
    if (window.confirm(question)) deleteTask(running, false)
  }

  /**
   * Deletes the Task as confirmed so far, after the usual delete question. If the server then
   * answers that it would start Queued Runs, for it or a Task deleted with it, asks about them once
   * more in the Runs dialog; a delete that starts no Run asks nothing further.
   */
  function deleteTask(
    stopSession: boolean,
    discardUnfinished: boolean,
    children: 'keep' | 'delete' = 'keep',
    runsAnswered?: number[],
  ) {
    let answered = runsAnswered
    askingAboutRuns(
      (again) => {
        answered = again ?? answered
        return remove.mutateAsync({ stopSession, discardUnfinished, children, runsAnswered: answered })
      },
      runs.ask('Delete', (affected) => deleteQuestion(task.title, affected)),
    ).then(
      // Keep the blocker cancels the deletion: nothing to report.
      (result) => (result.done ? onDeleted() : remove.reset()),
      (error: Error) =>
        confirmDiscard(error, task, 'Delete the Task', {
          // The stop and the Runs stay confirmed, though either may have changed by now.
          discard: () => deleteTask(stopSession, true, children, answered),
          decline: () => remove.reset(), // which cancels the deletion: nothing to report
        }),
    )
  }

  const deleteError = otherError(remove.error)

  const parts: Record<Part, ReactNode> = {
    head: (
      <div className="task-panel-head">
        {editing ? (
          <TaskTextForm task={task} onDone={closeEditor} reportUnsaved={reportUnsaved} />
        ) : (
          <div ref={titleRow} className="panel-title-row">
            {/* Takes the focus when the Task opens in place of the board. */}
            <h2 tabIndex={-1}>{shownTitle}</h2>
            {!linked && (
              <IconButton
                icon="pencil"
                label="Edit"
                detail="The title and body"
                onClick={() => setEditing(true)}
              />
            )}
          </div>
        )}
        {linked && (
          <p className="panel-linked">
            Title and body come from{' '}
            <a href={task.issue_url ?? undefined} target="_blank" rel="noreferrer">
              issue #{task.issue_number}
            </a>
            {task.issue_author && ` by ${task.issue_author}`}. Edit them on GitHub.
          </p>
        )}
        <StateMarkers task={task} hideProgress />
        <ClosedBySuggestion task={task} onOpen={onOpenTask} />
        <IssueStillOpen task={task} />
        <ClaimSection task={task} />
      </div>
    ),
    actions: !pinned && (
      <div className="task-panel-actions">
        {take.outcome && <IntakeOutcome outcome={take.outcome} />}
        {intakeActions || (
          <>
            <SessionControls
              task={task}
              opening={opening}
              inPanel
              beside={<MoveButton task={task} moving={moving} />}
            />
            <ContinueFresh key={task.id} taskId={task.id} />
          </>
        )}
        {alerts}
      </div>
    ),
    body: !editing && (
      <section aria-label="Body">
        {shownBody ? (
          // In Intake it is shown whole, to be read before you take it on.
          <ClampedBody whole={take.inIntake}>
            <Markdown
              projectId={task.project_id}
              text={shownBody}
              baseUrl={task.issue_url ?? undefined}
              repo={project?.github_repo ?? undefined}
            />
          </ClampedBody>
        ) : (
          <p className="panel-empty">This Task has no body.</p>
        )}
      </section>
    ),
    children: <ChildTasksSection task={task} onOpen={onOpenTask} inIntake={take.inIntake} />,
    rows: (
      <div className="fold-rows">
        {/* Keyed, so that one Task's fold and refusal don't show on the next. */}
        <PrioritySection key={task.id} task={task} />
        <ParentTaskRow task={task} />
        <BlockersSection task={task} onOpen={onOpenTask} />
        <LabelsSection task={task} />
        {task.worktree_path && <WorktreeSection task={task} path={task.worktree_path} />}
        {/* Under the Worktree's row, but not in it: a merge removes the Worktree, and what it came
            to is told here. */}
        <PullRequestSection
          key={task.id}
          taskId={task.id}
          hasBranch={task.worktree_path !== null && task.worktree_branch !== null}
          unfinishedRun={task.has_unfinished_run}
          style={task.worktree_path ? UNDER_WORKTREE : IN_ITS_PLACE}
        />
      </div>
    ),
    handoff: <HandoffNoteSection task={task} drafts={noteDrafts} headingIcon="note" />,
    timeline: (
      <Timeline
        taskId={task.id}
        column={task.column}
        projectId={task.project_id}
        issueNumber={task.issue_number}
        issueUrl={task.issue_url}
        repo={project?.github_repo ?? undefined}
        headingIcon="comments"
        whole={take.inIntake}
        reading={take.comments}
        readBefore={take.commentsBefore}
        reportUnsaved={reportUnsaved}
      />
    ),
    publish: canLink && <PublishAsIssue taskId={task.id} />,
    link: canLink && <LinkToIssue taskId={task.id} />,
    delete: (
      <div className="panel-delete">
        {deleteError && <p role="alert">{deleteError}</p>}
        {notesError && <p role="alert">{notesError}</p>}
        <button
          type="button"
          data-variant="danger"
          onClick={confirmDelete}
          disabled={remove.isPending || askingNotes}
        >
          <Icon name="trash" />
          Delete
        </button>
      </div>
    ),
  }

  return (
    <aside
      ref={panel}
      aria-label="Task details"
      className={placement === 'full' ? 'task-panel fits-phone' : 'task-panel'}
      data-placement={placement}
      data-columns={twoColumns ? 2 : 1}
      data-pinned={pinned || undefined}
      data-loading-another={loadingAnother || undefined}
      aria-busy={loadingAnother}
      style={{
        ...projectColour,
        ...PLACEMENT_STYLES[placement],
      }}
    >
      <div ref={top} className="panel-top">
        <div className="panel-top-path">
          <TaskPath task={task} onOpen={onOpenTask} inert={loadingAnother} />
          {loadingAnother && (
            <p role="status" className="loading-line">
              Loading the Task you opened…
            </p>
          )}
          {openFailure !== null && <p role="alert">Could not open the Task: {openFailure}</p>}
        </div>
        <IconButton icon="close" label="Close" onClick={onClose} />
      </div>
      <div className="task-panel-parts" inert={loadingAnother}>
        {/* Keyed, so that each keeps its state when the window's width changes their order. */}
        {(twoColumns ? TWO_COLUMNS : ONE_COLUMN).map((part) => (
          <Fragment key={part}>{parts[part]}</Fragment>
        ))}
      </div>
      {pinned && (
        <div className="intake-foot" inert={loadingAnother}>
          {intakeActions}
        </div>
      )}
      {/* Its questions too, as one may be open already. */}
      <div inert={loadingAnother} style={{ display: 'contents' }}>
        {runs.dialog}
        {askingChildren !== null && (
          <DeleteParentDialog
            question={askingChildren.question}
            comingBack={askingChildren.comingBack}
            childCount={task.children.length}
            hasParent={task.parent_id != null}
            onCancel={() => setAskingChildren(null)}
            onConfirm={(children) => {
              setAskingChildren(null)
              deleteTask(task.has_session === true, false, children)
            }}
          />
        )}
      </div>
    </aside>
  )
}

/**
 * An inert element loses the focus. When loading ends with the same Task still shown, as after a
 * failed read, gives it back to the element in the panel that had it, unless it has gone elsewhere.
 */
function useKeptFocus(panel: RefObject<HTMLElement | null>, inert: boolean) {
  const had = useRef<HTMLElement | null>(null)
  useLayoutEffect(() => {
    const focused = document.activeElement
    if (inert) {
      // Still focused here: the browser takes the focus away only after this.
      had.current =
        focused instanceof HTMLElement && panel.current?.contains(focused) ? focused : null
      return
    }
    if (had.current && focused === document.body) had.current.focus({ preventScroll: true })
    had.current = null
  }, [panel, inert])
}

/**
 * Keeps what is scrolled into view in the panel out from under its top row, which is stuck there
 * and as tall as the path in it needs. The panel scrolls, or with `inPage` the page does.
 */
function useScrollPadding(inPage: boolean) {
  const panel = useRef<HTMLElement>(null)
  const top = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const scroller = inPage ? document.documentElement : panel.current
    const row = top.current
    if (!scroller || !row) return
    const observer = new ResizeObserver(() => {
      scroller.style.scrollPaddingTop = `${row.offsetHeight + 8}px`
    })
    observer.observe(row)
    return () => {
      observer.disconnect()
      scroller.style.scrollPaddingTop = ''
    }
  }, [inPage])
  return { panel, top }
}

/**
 * A Local Task's title and body, to edit together. The draft is from the moment this opens, and
 * only what is changed in it is saved, so that a newer title or body is not overwritten. A changed
 * body keeps the path of every file added to it since. While it
 * is being saved nothing can be typed, as that would be lost when the form closes. Files can be
 * attached, except to a Task in Done, and are uploaded once the title and body are saved.
 */
function TaskTextForm({
  task,
  onDone,
  reportUnsaved,
}: {
  task: Task
  onDone: () => void
  reportUnsaved: UnsavedText['report']
}) {
  const update = useUpdateTask(task.id)
  const [from] = useState<TaskText>({ title: task.title, body: task.body ?? '' })
  const [draft, setDraft] = useState(from)
  const changes = changedText(from, draft)
  const files = useTaskFiles(update.isPending, onDone)
  const { phase, sending } = files
  const writing = phase.at === 'writing'
  useReportUnsaved(changes !== null || files.chosen.length > 0, reportUnsaved)

  function save(event: FormEvent) {
    event.preventDefault()
    if (!writing) return // saved, and on to the files
    files.clearRefusals()
    saveThenUpload(
      changes,
      (edit, then) => update.mutate(edit, { onSuccess: then }),
      () => files.uploadTo({ taskId: task.id }),
    )
  }

  return (
    <form ref={files.form} onSubmit={save} className="task-text-form">
      <label>
        Title
        <input
          value={draft.title}
          onChange={(e) => setDraft({ ...draft, title: e.target.value })}
          readOnly={sending || !writing}
          required
          autoFocus
        />
      </label>
      <label>
        Body (markdown)
        <textarea
          value={draft.body}
          onChange={(e) => setDraft({ ...draft, body: e.target.value })}
          readOnly={sending || !writing}
          rows={10}
        />
      </label>
      <ChosenFiles files={files} />
      {update.error && <p role="alert">{update.error.message}</p>}
      <UploadOutcome
        files={files}
        savedNote={changes ? 'The changes were saved, but' : undefined}
      />
      <div className="form-actions">
        {phase.at === 'failed' ? (
          <FailedActions files={files} />
        ) : (
          <>
            <button type="submit" data-variant="primary" disabled={sending}>
              {update.isPending ? 'Saving…' : 'Save'}
            </button>
            <FileButton files={files} column={task.column} />
            {writing && (
              <button type="button" disabled={sending} onClick={onDone}>
                Cancel
              </button>
            )}
          </>
        )}
      </div>
      {files.picker.input}
    </form>
  )
}

/**
 * Where a Task's Worktree is and which branch it was made on, each to copy, and, while the Task has
 * no live Session, **Remove Worktree**, which asks first if that would discard unfinished work, in a
 * row that folds. Always in view are whether a Done Task kept it for the unfinished work it holds,
 * and why it could not be removed.
 */
function WorktreeSection({ task, path }: { task: Task; path: string }) {
  const remove = useRemoveWorktree(task.id)
  const branch = task.worktree_branch

  function removeWorktree() {
    remove.mutate(false, {
      onError: (error) =>
        confirmDiscard(error, task, 'Remove it', {
          discard: () => remove.mutate(true),
          decline: () => remove.reset(), // which changes nothing: nothing to report
        }),
    })
  }

  const removeError = otherError(remove.error)

  return (
    <FoldRow
      label="Worktree"
      icon="branch"
      name="Worktree"
      summary={branch ?? path}
      openAtFirst={task.worktree_unfinished}
      notice={
        task.worktree_unfinished && (
          <p role="status" className="warning worktree-unfinished">
            This Worktree holds unfinished work, so it was kept.
          </p>
        )
      }
      always={
        removeError && <p role="alert">Could not remove the Worktree: {removeError}</p>
      }
    >
      <div>
        Worktree directory
        <CopyableText text={path} copyLabel="Copy Worktree directory" />
      </div>
      {branch && (
        <div>
          Worktree branch
          <CopyableText text={branch} copyLabel="Copy Worktree branch" />
        </div>
      )}
      {task.has_session === false && (
        <button
          type="button"
          onClick={removeWorktree}
          disabled={remove.isPending}
          style={{ justifySelf: 'start' }}
        >
          {remove.isPending ? 'Removing…' : 'Remove Worktree'}
        </button>
      )}
    </FoldRow>
  )
}

/**
 * If `error` refuses to discard the unfinished work in the Task's Worktree, ask whether to do
 * what `action` says and discard it, then call `discard` or `decline`. Any other error is left
 * alone.
 */
function confirmDiscard(
  error: Error,
  task: Task,
  action: string,
  answers: { discard: () => void; decline: () => void },
) {
  const unfinished = unfinishedWorkRefusal(error)
  if (unfinished === null) return
  const question =
    `The Worktree of "${task.title}" holds unfinished work: ${unfinished} ` +
    `${action} and discard that? Its branch is kept. This cannot be undone.`
  if (window.confirm(question)) answers.discard()
  else answers.decline()
}

/**
 * An error's message to show; null for a refusal to discard unfinished work, or one for Queued
 * Runs, which are asked.
 */
function otherError(error: Error | null): string | null {
  if (!error || unfinishedWorkRefusal(error) !== null || queuedRunsRefusal(error) !== null) return null
  return error.message
}

/** Ties a Local Task to an open Issue by its number. */
function LinkToIssue({ taskId }: { taskId: number }) {
  const link = useLinkTask(taskId)
  const [number, setNumber] = useState('')

  function submit(event: FormEvent) {
    event.preventDefault()
    link.mutate(Number(number))
  }

  return (
    <form onSubmit={submit} className="link-issue" style={{ display: 'grid', gap: '0.5rem' }}>
      <label>
        Issue number
        <input
          type="number"
          min={1}
          step={1}
          value={number}
          onChange={(e) => setNumber(e.target.value)}
          required
        />
      </label>
      <p style={{ margin: 0, fontSize: '0.85rem' }}>
        The Issue's title and body will replace this Task's text.
      </p>
      {link.error && (
        <p role="alert" style={{ margin: 0, overflowWrap: 'anywhere' }}>
          Could not link: {link.error.message}
        </p>
      )}
      <button
        type="submit"
        data-variant="primary"
        disabled={link.isPending}
        style={{ justifySelf: 'start' }}
      >
        {link.isPending ? 'Linking…' : 'Link to issue'}
      </button>
    </form>
  )
}
