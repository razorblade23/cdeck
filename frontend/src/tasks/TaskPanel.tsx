import { useState, type CSSProperties, type FormEvent, type ReactNode } from 'react'
import { useAgentName } from '../agents/api'
import { LAYERS } from '../layers'
import { Markdown } from '../markdown/Markdown'
import { usePanelPlacement } from '../layout'
import { useProjects } from '../projects/api'
import {
  unfinishedWorkRefusal,
  useDeleteTask,
  useLinkTask,
  useRemoveWorktree,
  useUpdateTask,
  type Task,
} from './api'
import { Timeline } from './Timeline'
import { CopyableText } from './CopyableText'
import { HandoffNoteSection } from './HandoffNote'
import { ChildTasksSection } from './ChildTasksSection'
import { DeleteParentDialog } from './DeleteParentDialog'
import { BlockersSection } from './BlockersSection'
import { ClaimSection } from './ClaimSection'
import { LabelsSection } from './LabelsSection'
import { MoveButton, type Moving } from './MoveButton'
import type { NoteDrafts } from './noteDrafts'
import { PullRequestSection } from './PullRequestSection'
import { TaskNumber } from './TaskNumber'
import { SessionControls, type Opening } from './SessionControls'

type Props = {
  task: Task
  onClose: () => void
  opening: Opening
  moving: Moving
  noteDrafts: NoteDrafts
  /** The Tasks of its Project that the board lists. */
  boardTasks: readonly Task[]
  /** Open another Task, such as a parent or a Child Task, in the panel. */
  onOpenTask: (taskId: number) => void
  /** Messages of the board that the panel would hide when it fills the window. */
  alerts?: ReactNode
}

const BESIDE_BOARD: CSSProperties = {
  width: '22rem',
  flexShrink: 0,
  padding: '1rem',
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
  padding: '1rem',
}

const FULL_SCREEN: CSSProperties = {
  position: 'fixed',
  inset: 0,
  zIndex: LAYERS.taskPanel,
  overflowY: 'auto',
  overscrollBehavior: 'contain',
  overflowWrap: 'anywhere',
  padding: '1rem',
}

/**
 * Detail panel: edit a Local Task's title and body (the body shows rendered, with Edit), or delete
 * a Task after confirming. A Linked Task's title and body come from its Issue, so they are
 * read-only, and the body is shown in full, rendered as markdown, with the timeline of the Task's
 * Notes and its Issue's Comments further down. The panel also shows the Task's Session, or offers Start or Resume, its Worktree
 * if it has one, and its Handoff note, which can be edited. In the phone layout it fills the
 * window and scrolls, and has **Move**. From 601 to 900 px it lies over the board's right edge.
 */
export function TaskPanel({
  task,
  onClose,
  opening,
  moving,
  noteDrafts,
  boardTasks,
  onOpenTask,
  alerts,
}: Props) {
  const placement = usePanelPlacement()
  const narrow = placement === 'full'
  const update = useUpdateTask(task.id)
  const remove = useDeleteTask(task.id)
  const [title, setTitle] = useState(task.title)
  const [body, setBody] = useState(task.body ?? '')
  const [editingBody, setEditingBody] = useState(false)
  // The question about a Parent Task's Child Tasks, while it is being asked.
  const [askingChildren, setAskingChildren] = useState<string | null>(null)
  const linked = task.issue_number !== null
  const agent = useAgentName(task.agent)
  const project = useProjects().data?.find((p) => p.id === task.project_id)
  const canLink = !linked && Boolean(project?.github_repo)

  function save(event: FormEvent) {
    event.preventDefault()
    if (linked) return
    update.mutate(
      // The body is sent only when edited: the draft is from when the panel opened, and may be
      // older than the Task's body.
      editingBody ? { title, body: body.trim() === '' ? null : body } : { title },
      { onSuccess: () => setEditingBody(false) },
    )
  }

  function confirmDelete() {
    const dismissal = linked
      ? ` Issue #${task.issue_number} will be dismissed: Sync will not bring it back.`
      : ''
    const running = task.has_session === true
    const stopping = running ? ` Its Session will be stopped, which ends ${agent}.` : ''
    const question = `Delete "${task.title}"?${stopping}${dismissal} This cannot be undone.`
    // A Parent Task asks what becomes of its Child Tasks in the same breath.
    if (task.children.length > 0) setAskingChildren(question)
    // Confirmed only if warned: a Session not known of here makes the delete be refused.
    else if (window.confirm(question)) deleteTask(running, false)
  }

  function deleteTask(
    stopSession: boolean,
    discardUnfinished: boolean,
    children: 'keep' | 'delete' = 'keep',
  ) {
    remove.mutate(
      { stopSession, discardUnfinished, children },
      {
        onSuccess: onClose,
        onError: (error) =>
          confirmDiscard(error, task, 'Delete the Task', {
            // The stop stays confirmed, though the Session may have been stopped by now.
            discard: () => deleteTask(stopSession, true, children),
            decline: () => remove.reset(), // which cancels the deletion: nothing to report
          }),
      },
    )
  }

  const error = update.error?.message ?? otherError(remove.error)

  return (
    <aside
      aria-label="Task details"
      className={narrow ? 'task-panel fits-phone' : 'task-panel'}
      style={placement === 'full' ? FULL_SCREEN : placement === 'over' ? OVER_BOARD : BESIDE_BOARD}
    >
      <div style={{ display: 'grid', marginBottom: '0.75rem' }}>
        <SessionControls task={task} opening={opening} />
      </div>
      {narrow && (
        <div style={{ marginBottom: '0.75rem' }}>
          <MoveButton task={task} moving={moving} />
        </div>
      )}
      {alerts}
      {task.worktree_path && <WorktreeSection task={task} path={task.worktree_path} />}
      <div style={{ marginBottom: '0.75rem' }}>
        <ChildTasksSection task={task} onOpen={onOpenTask} />
      </div>
      {task.claim && (
        <div style={{ marginBottom: '0.75rem' }}>
          <ClaimSection task={task} />
        </div>
      )}
      <div style={{ marginBottom: '0.75rem' }}>
        <BlockersSection task={task} boardTasks={boardTasks} onOpen={onOpenTask} />
      </div>
      <div style={{ marginBottom: '0.75rem' }}>
        <LabelsSection task={task} />
      </div>
      <div style={{ marginBottom: '0.75rem' }}>
        <HandoffNoteSection task={task} drafts={noteDrafts} />
      </div>
      <form onSubmit={save} style={{ display: 'grid', gap: '0.75rem' }}>
        <p style={{ margin: 0 }}>
          <TaskNumber taskId={task.id} />
        </p>
        {linked && (
          <p style={{ margin: 0, fontSize: '0.85rem' }}>
            Title and body come from{' '}
            <a href={task.issue_url ?? undefined} target="_blank" rel="noreferrer">
              issue #{task.issue_number}
            </a>
            . Edit them on GitHub.
          </p>
        )}
        {/* A Linked Task shows the Task itself, so a Sync's changes appear while it is open. */}
        <label>
          Title
          <input
            value={linked ? task.title : title}
            onChange={(e) => setTitle(e.target.value)}
            readOnly={linked}
            required
          />
        </label>
        {linked || !editingBody ? (
          // Rendered, not a box, so that all of it shows and only the panel or page scrolls.
          <div>
            Body
            {task.body ? (
              <Markdown
                text={task.body}
                baseUrl={task.issue_url ?? undefined}
                repo={project?.github_repo ?? undefined}
              />
            ) : (
              <p style={{ margin: 0 }}>
                <em>This Task has no body.</em>
              </p>
            )}
            {!linked && (
              <button
                type="button"
                onClick={() => {
                  setBody(task.body ?? '')
                  setEditingBody(true)
                }}
              >
                Edit
              </button>
            )}
          </div>
        ) : (
          <div style={{ display: 'grid', gap: '0.5rem' }}>
            <label>
              Body (markdown)
              <textarea
                value={body}
                onChange={(e) => setBody(e.target.value)}
                rows={10}
                autoFocus
              />
            </label>
            <div style={{ display: 'flex', gap: '0.5rem' }}>
              <button type="submit" data-variant="primary" disabled={update.isPending}>
                Save
              </button>
              <button
                type="button"
                disabled={update.isPending}
                onClick={() => {
                  setBody(task.body ?? '')
                  setEditingBody(false)
                  update.reset()
                }}
              >
                Cancel
              </button>
            </div>
          </div>
        )}
        {error && (
          <p role="alert" style={{ margin: 0 }}>
            {error}
          </p>
        )}
        <div style={{ display: 'flex', gap: '0.5rem' }}>
          {!linked && !editingBody && (
            <button type="submit" data-variant="primary" disabled={update.isPending}>
              Save
            </button>
          )}
          <button type="button" onClick={onClose}>
            Close
          </button>
          <button
            type="button"
            data-variant="danger"
            onClick={confirmDelete}
            disabled={remove.isPending}
          >
            Delete
          </button>
        </div>
      </form>
      {askingChildren !== null && (
        <DeleteParentDialog
          question={askingChildren}
          childCount={task.children.length}
          hasParent={task.parent_id != null}
          onCancel={() => setAskingChildren(null)}
          onConfirm={(children) => {
            setAskingChildren(null)
            deleteTask(task.has_session === true, false, children)
          }}
        />
      )}
      <div style={{ marginTop: '1.5rem' }}>
        <Timeline
          taskId={task.id}
          issueNumber={task.issue_number}
          issueUrl={task.issue_url}
          repo={project?.github_repo ?? undefined}
        />
      </div>
      {canLink && <LinkToIssue taskId={task.id} />}
    </aside>
  )
}

/**
 * Where a Task's Worktree is and which branch it was made on, each to copy, whether a Done Task
 * kept it for the unfinished work it holds, and, while the Task has no live Session, **Remove
 * Worktree**, which asks first if that would discard unfinished work.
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
    <section aria-label="Worktree" style={{ display: 'grid', gap: 4, marginBottom: '0.75rem' }}>
      {task.worktree_unfinished && (
        <p role="status" className="warning" style={{ margin: 0, fontWeight: 'bold' }}>
          This Worktree holds unfinished work, so it was kept.
        </p>
      )}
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
      <PullRequestSection
        taskId={task.id}
        hasBranch={branch !== null}
        unfinishedRun={task.has_unfinished_run}
      />
      {removeError && (
        <p role="alert" style={{ margin: 0, overflowWrap: 'anywhere' }}>
          Could not remove the Worktree: {removeError}
        </p>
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
    </section>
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

/** An error's message to show; null for a refusal to discard unfinished work, which is asked. */
function otherError(error: Error | null): string | null {
  return error && unfinishedWorkRefusal(error) === null ? error.message : null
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
    <form onSubmit={submit} style={{ display: 'grid', gap: '0.5rem', marginTop: '1.5rem' }}>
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
