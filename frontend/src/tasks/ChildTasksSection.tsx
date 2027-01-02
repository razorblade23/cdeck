import { useEffect, useId, useRef, useState, type FormEvent } from 'react'
import { Icon, type IconName } from '../icons'
import { RunChildrenButton } from '../workflows/RunChildrenButton'
import { useCreateTask, useParentChoices, useSetParent, type Task } from './api'
import { childRunCounts, progressShare, progressWords } from './childTasks'
import { FoldContent, FoldHeading, FoldRow } from './Fold'
import { childTasksOpenAtFirst, parentSummary, splitChildren } from './panelParts'
import { childPlace, parentNotes } from './parentCard'
import { BlockedMarker, ChildRunCounts } from './StateMarkers'
import { namedTask, taskNumber } from './taskNumber'

type Child = Task['children'][number]

/** The choice of a Task's parent, as a folded row of the Task panel. */
export function ParentTaskRow({ task }: { task: Task }) {
  const setParent = useSetParent(task.id)
  // Every open Task of the Project it may go under, the Child Tasks that have no Card included.
  const choices = useParentChoices(task.id).data ?? []
  const parentId = task.parent_id ?? null

  return (
    <FoldRow
      label="Parent Task"
      icon="parent"
      name="Parent Task"
      summary={parentSummary(task)}
      always={setParent.error && <small role="alert">{setParent.error.message}</small>}
    >
      <select
        aria-label="Parent Task"
        value={task.parent_id ?? ''}
        disabled={setParent.isPending}
        onChange={(event) =>
          setParent.mutate(event.target.value === '' ? null : Number(event.target.value))
        }
      >
        <option value="">None</option>
        {parentId !== null && !choices.some((c) => c.id === parentId) && (
          <option value={parentId}>
            {namedTask(task.parent_number, task.parent_title)}
          </option>
        )}
        {choices.map((choice) => (
          <option key={choice.id} value={choice.id}>
            {taskNumber(choice.number)} {choice.title}
          </option>
        ))}
      </select>
    </FoldRow>
  )
}

/**
 * The Task's Child Tasks in its panel: how many are done, which folds the list, the unfinished
 * ones, the done ones behind a button of their own, and a field to add one. What the Parent Task
 * says of itself and **Run children** show folded too. With no Child Tasks, only a button to add
 * the first.
 */
export function ChildTasksSection({
  task,
  onOpen,
  inIntake,
}: {
  task: Task
  /** Open another Task in this panel. */
  onOpen: (taskId: number) => void
  /** Nothing is run or added in a Task in Intake. */
  inIntake?: boolean
}) {
  const [open, setOpen] = useState(() => childTasksOpenAtFirst(task))
  const [showDone, setShowDone] = useState(false)
  const id = useId()
  const doneId = useId()
  const create = useCreateTask(task.project_id)
  const { unfinished, done } = splitChildren(task)
  const any = task.children.length > 0
  const runs = childRunCounts(task)
  const rows = (children: Child[]) => (
    <ul className="child-rows">
      {children.map((child) => (
        <ChildRow
          key={child.id}
          child={child}
          parentId={task.id}
          blocked={task.blocked_child_ids.includes(child.id)}
          onOpen={onOpen}
        />
      ))}
    </ul>
  )

  return (
    <section aria-label="Child Tasks" className="child-tasks">
      {any && (
        <FoldHeading
          icon="childTasks"
          name="Child Tasks"
          summary={
            runs ? (
              <ChildRunCounts states={runs} />
            ) : (
              <>
                {task.child_progress && (
                  <span className="state-bar" aria-hidden="true">
                    <span style={{ width: `${progressShare(task) * 100}%` }} />
                  </span>
                )}
                {progressWords(task)}
              </>
            )
          }
          open={open}
          onToggle={() => setOpen(!open)}
          controls={id}
        />
      )}
      {parentNotes(task).map((note) => (
        <small key={note.kind} role="status" className="child-tasks-note">
          {note.text}
        </small>
      ))}
      {!inIntake && <RunChildrenButton task={task} />}
      <FoldContent id={id} open={open || !any}>
        {unfinished.length > 0 && rows(unfinished)}
        {unfinished.length > 0 && done.length > 0 && (
          <button
            type="button"
            className="quiet-button"
            aria-expanded={showDone}
            aria-controls={doneId}
            onClick={() => setShowDone(!showDone)}
          >
            <Icon name="chevronDown" className="fold-chevron" />
            {showDone ? 'Hide done' : `Show ${done.length} done`}
          </button>
        )}
        {done.length > 0 && (
          <FoldContent id={doneId} open={showDone || unfinished.length === 0}>
            {rows(done)}
          </FoldContent>
        )}
        {!inIntake && (
          <AddChildTask
            asField={any}
            pending={create.isPending}
            onAdd={(title, onAdded) =>
              create.mutate({ title, column: 'later', parent_id: task.id }, { onSuccess: onAdded })
            }
          />
        )}
      </FoldContent>
      {create.error && <small role="alert">{create.error.message}</small>}
    </section>
  )
}

/** The icon of where a Child Task is, beside its place in words. */
function childIcon(child: Child): IconName {
  if (child.column === 'done') return 'check'
  return child.column === 'now' ? 'circleDot' : 'circle'
}

/** One Child Task: a full-width button that opens it in the panel. */
function ChildRow({
  child,
  parentId,
  blocked,
  onOpen,
}: {
  child: Child
  parentId: number
  blocked: boolean
  onOpen: (taskId: number) => void
}) {
  const place = childPlace(child, parentId)
  return (
    <li>
      <button
        type="button"
        className="child-row"
        data-column={child.column}
        onClick={() => onOpen(child.id)}
      >
        <Icon name={childIcon(child)} />
        <span className="task-number">{taskNumber(child.number)}</span>{' '}
        <span className="child-title">{child.title}</span>{' '}
        <span className="child-place">
          {blocked && <BlockedMarker iconOnly />}{' '}
          <span
            className={place.tone ? 'desk-state' : place.waiting ? 'loading-line' : undefined}
            data-tone={place.tone ?? undefined}
          >
            {place.text}
          </span>
        </span>
      </button>
    </li>
  )
}

/** A field for a new Child Task, which with none yet (`asField` false) is first a quiet button. */
function AddChildTask({
  asField,
  pending,
  onAdd,
}: {
  asField: boolean
  pending: boolean
  onAdd: (title: string, onAdded: () => void) => void
}) {
  const [title, setTitle] = useState('')
  const [adding, setAdding] = useState(false)
  const field = useRef<HTMLInputElement>(null)

  // The button pressed has gone: the keys go to the field in its place.
  useEffect(() => {
    if (adding) field.current?.focus()
  }, [adding])

  function add(event: FormEvent) {
    event.preventDefault()
    const trimmed = title.trim()
    if (!trimmed) return
    const form = event.currentTarget as HTMLFormElement
    onAdd(trimmed, () => {
      // Ready for the next one: Add loses the focus while it is disabled. Not if the focus has gone
      // elsewhere meanwhile.
      const focused = document.activeElement
      if (focused === document.body || form.contains(focused)) field.current?.focus()
      setTitle('')
    })
  }

  if (!asField && !adding) {
    return (
      <button type="button" className="quiet-button" onClick={() => setAdding(true)}>
        <Icon name="plus" />
        Add a Child Task
      </button>
    )
  }
  return (
    <form onSubmit={add} className="add-row">
      <input
        ref={field}
        aria-label="New Child Task"
        placeholder="Add a Child Task"
        value={title}
        onChange={(event) => setTitle(event.target.value)}
      />
      <button type="submit" disabled={pending || !title.trim()}>
        Add
      </button>
    </form>
  )
}
