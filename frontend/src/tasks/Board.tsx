import { useState, type FormEvent } from 'react'
import {
  DndContext,
  PointerSensor,
  closestCorners,
  useDroppable,
  useSensor,
  useSensors,
  type DragEndEvent,
} from '@dnd-kit/core'
import { SortableContext, useSortable, verticalListSortingStrategy } from '@dnd-kit/sortable'
import { CSS } from '@dnd-kit/utilities'
import {
  COLUMNS,
  busyRefusal,
  launchFailed,
  useBoard,
  useCreateTask,
  useMoveTask,
  useOpenSession,
  wipRefusal,
  type CardTask,
  type ColumnName,
  type NowTask,
  type OpenSessionRequest,
  type SwapDestination,
} from './api'
import { SessionControls, SessionError, type Opening } from './SessionControls'
import { StopAndContinueDialog } from './StopAndContinueDialog'
import { StopOnDoneDialog } from './StopOnDoneDialog'
import { SwapDialog } from './SwapDialog'
import { TaskPanel } from './TaskPanel'

type Swap = { swap_out_task_id: number; swap_destination: SwapDestination }
/** A refused move, create, Start or Resume, waiting for the user to pick a Task to swap out. */
type PendingSwap = { nowTasks: NowTask[]; retry: (swap: Swap) => void }
/** A move to Done of a Task with a live Session, waiting to hear whether to Stop it. */
type PendingDone = { title: string; confirm: (stopSession: boolean) => void }
/**
 * A Start or Resume refused for a busy Project, waiting to hear whether to Stop the Session holding
 * it.
 */
type PendingStop = { holdingTitle: string; confirm: () => void }

export function Board(props: {
  projectId: number
  initialOpenTaskId: number | null
  onOpenInProject: (projectId: number, taskId: number) => void
}) {
  const { projectId } = props
  const [allDone, setAllDone] = useState(false)
  const board = useBoard(projectId, allDone)
  const [openTaskId, setOpenTaskId] = useState<number | null>(props.initialOpenTaskId)
  const [pendingSwap, setPendingSwap] = useState<PendingSwap | null>(null)
  const [pendingDone, setPendingDone] = useState<PendingDone | null>(null)
  const [pendingStop, setPendingStop] = useState<PendingStop | null>(null)
  const move = useMoveTask(projectId, allDone)
  const session = useOpenSession()
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 5 } }))

  function onDragEnd({ active, over }: DragEndEvent) {
    if (!over || !board.data) return
    const taskId = Number(active.id)
    const overId = String(over.id)
    let column: ColumnName
    let position: number
    if (overId.startsWith('column-')) {
      column = overId.slice('column-'.length) as ColumnName
      position = board.data[column].length
    } else {
      const overTask = COLUMNS.flatMap((c) => board.data[c.name]).find(
        (t) => t.id === Number(overId),
      )
      if (!overTask) return
      column = overTask.column
      position = board.data[column].findIndex((t) => t.id === overTask.id)
    }
    const current = board.data[column].findIndex((t) => t.id === taskId)
    if (current === position) return
    const vars = { taskId, column, position, stop_session: false }
    const task = COLUMNS.flatMap((c) => board.data[c.name]).find((t) => t.id === taskId)
    if (column === 'done' && task?.column !== 'done' && task?.has_session) {
      // Asked before the move is made, so that cancelling leaves the board alone.
      setPendingDone({
        title: task.title,
        confirm: (stopSession) => requestMove({ ...vars, stop_session: stopSession }),
      })
      return
    }
    requestMove(vars)
  }

  function requestMove(vars: Parameters<typeof move.mutate>[0]) {
    move.mutate(vars, {
      onError: (error) => {
        const nowTasks = wipRefusal(error)
        if (nowTasks) {
          setPendingSwap({ nowTasks, retry: (swap) => move.mutate({ ...vars, ...swap }) })
        }
      },
    })
  }

  /** Each retry after a refusal keeps what the user chose for the ones before it. */
  function openSession(request: OpenSessionRequest) {
    session.mutate(request, {
      onError: (error) => {
        const nowTasks = wipRefusal(error)
        if (nowTasks) {
          setPendingSwap({ nowTasks, retry: (swap) => openSession({ ...request, ...swap }) })
        }
        const holdingTitle = busyRefusal(error)
        if (holdingTitle !== null) {
          setPendingStop({
            holdingTitle,
            confirm: () => openSession({ ...request, stop_other_session: true }),
          })
        }
      },
    })
  }

  const opening: Opening = {
    pending: session.isPending ? session.variables : null,
    onOpenSession: (taskId, resume) => {
      // What an earlier refusal asked no longer stands: its holding Task may not hold any more.
      setPendingSwap(null)
      setPendingStop(null)
      openSession({ taskId, resume, stop_other_session: false })
    },
  }

  function openTask(task: CardTask) {
    if (task.project_id === projectId) setOpenTaskId(task.id)
    else props.onOpenInProject(task.project_id, task.id)
  }

  if (board.isPending) return <p>Loading…</p>
  // A failed refetch keeps the board last loaded, so an open panel and its drafts survive.
  if (!board.data) return <p role="alert">Could not load the board.</p>

  const openedTask = COLUMNS.flatMap((c) => board.data[c.name]).find((t) => t.id === openTaskId)

  return (
    <>
    {move.isError && !wipRefusal(move.error) && (
      <p role="alert" style={{ color: 'crimson' }}>
        Could not move the task: {move.error.message}
      </p>
    )}
    {session.isError && !wipRefusal(session.error) && busyRefusal(session.error) === null && (
      <SessionError
        error={session.error}
        // A conversation that can't be resumed, as once Claude has deleted it, leaves Start fresh.
        onStartFresh={
          session.variables.resume && launchFailed(session.error)
            ? () => opening.onOpenSession(session.variables.taskId, false)
            : undefined
        }
      />
    )}
    {board.data.sessions_error && (
      <p role="alert" style={{ color: 'crimson', overflowWrap: 'anywhere' }}>
        Sessions are unavailable: {board.data.sessions_error}
      </p>
    )}
    <DndContext sensors={sensors} collisionDetection={closestCorners} onDragEnd={onDragEnd}>
    {pendingSwap && (
      <SwapDialog
        nowTasks={pendingSwap.nowTasks}
        onCancel={() => setPendingSwap(null)}
        onConfirm={(swap) => {
          pendingSwap.retry(swap)
          setPendingSwap(null)
        }}
      />
    )}
    {pendingStop && (
      <StopAndContinueDialog
        holdingTitle={pendingStop.holdingTitle}
        onCancel={() => setPendingStop(null)}
        onConfirm={() => {
          pendingStop.confirm()
          setPendingStop(null)
        }}
      />
    )}
    {pendingDone && (
      <StopOnDoneDialog
        title={pendingDone.title}
        onCancel={() => setPendingDone(null)}
        onConfirm={(stopSession) => {
          pendingDone.confirm(stopSession)
          setPendingDone(null)
        }}
      />
    )}
    <div style={{ display: 'grid', gap: '1rem' }}>
      <Column
        projectId={projectId}
        name="now"
        label="Now"
        tasks={board.data.now}
        onOpen={openTask}
        onWipRefused={setPendingSwap}
        opening={opening}
        wip={board.data.wip}
      />
      <div style={{ display: 'flex', gap: '1rem', alignItems: 'flex-start' }}>
        {COLUMNS.filter((c) => c.name !== 'now').map((column) => (
          <Column
            key={column.name}
            projectId={projectId}
            name={column.name}
            label={column.label}
            tasks={board.data[column.name]}
            onOpen={openTask}
            onWipRefused={setPendingSwap}
            opening={opening}
            allDone={allDone}
            onToggleAllDone={() => setAllDone((value) => !value)}
          />
        ))}
        {openedTask && (
          <TaskPanel
            // Remounts if the Task gains or loses its Issue, so the fields start from its text.
            key={`${openedTask.id}:${openedTask.issue_number}`}
            task={openedTask}
            onClose={() => setOpenTaskId(null)}
            opening={opening}
          />
        )}
      </div>
    </div>
    </DndContext>
    </>
  )
}

function Column(props: {
  projectId: number
  name: ColumnName
  label: string
  tasks: CardTask[]
  onOpen: (task: CardTask) => void
  onWipRefused: (swap: PendingSwap) => void
  opening: Opening
  allDone?: boolean
  onToggleAllDone?: () => void
  /** Only the Now strip carries the WIP status. */
  wip?: { count: number; target: number; cap: number; over_target: boolean }
}) {
  const [adding, setAdding] = useState(false)
  const { setNodeRef } = useDroppable({ id: `column-${props.name}` })
  return (
    <section
      ref={setNodeRef}
      aria-label={props.label}
      style={{
        flex: 1,
        minWidth: 0,
        background: props.wip?.over_target ? '#f59e0b33' : '#8881',
        border: props.wip?.over_target ? '1px solid #f59e0b' : '1px solid transparent',
        borderRadius: 6,
        padding: '0.5rem',
      }}
    >
      <header style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <h2 style={{ fontSize: '1rem', margin: 0 }}>
          {props.label}
          {props.wip && (
            <small style={{ marginLeft: 8, fontWeight: 'normal' }}>
              {props.wip.count} of {props.wip.target}
              {props.wip.over_target && ' (over target)'}
            </small>
          )}
        </h2>
        <button aria-label={`Add task to ${props.label}`} onClick={() => setAdding(true)}>
          +
        </button>
      </header>
      {props.name === 'done' && (
        <label style={{ fontSize: '0.85rem' }}>
          <input type="checkbox" checked={props.allDone} onChange={props.onToggleAllDone} /> Show
          all (default: last 14 days)
        </label>
      )}
      <SortableContext items={props.tasks.map((t) => t.id)} strategy={verticalListSortingStrategy}>
        <ul
          style={{
            listStyle: 'none',
            padding: 0,
            margin: '0.5rem 0',
            display: 'grid',
            gap: 6,
            minHeight: 40,
          }}
        >
          {props.tasks.map((task) => (
            <SortableCard
              key={task.id}
              task={task}
              onOpen={props.onOpen}
              opening={props.opening}
            />
          ))}
        </ul>
      </SortableContext>
      {adding && (
        <NewTask
          projectId={props.projectId}
          column={props.name}
          onDone={() => setAdding(false)}
          onWipRefused={props.onWipRefused}
        />
      )}
    </section>
  )
}

function SortableCard({
  task,
  onOpen,
  opening,
}: {
  task: CardTask
  onOpen: (task: CardTask) => void
  opening: Opening
}) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({
    id: task.id,
  })
  return (
    <li
      ref={setNodeRef}
      style={{
        transform: CSS.Transform.toString(transform),
        transition,
        opacity: isDragging ? 0.5 : 1,
        // Long unbroken titles and label names wrap rather than widen the column's Cards.
        minWidth: 0,
        overflowWrap: 'anywhere',
      }}
      {...attributes}
      {...listeners}
    >
      <button
        onClick={() => onOpen(task)}
        style={{ width: '100%', textAlign: 'left', padding: '0.5rem' }}
      >
        {task.project_name && (
          <small style={{ display: 'block', opacity: 0.7 }}>{task.project_name}</small>
        )}
        {task.title}
      </button>
      {/* Outside the button, as its own buttons can't nest in it. No drag starts from here. */}
      <div onPointerDown={(e) => e.stopPropagation()} style={{ display: 'grid' }}>
        <SessionControls task={task} opening={opening} offerTerminal />
      </div>
      {task.issue_url && (
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4, fontSize: '0.85rem' }}>
          {/* Outside the button: a link can't nest in it. Pressing it must not start a drag. */}
          <a
            href={task.issue_url}
            target="_blank"
            rel="noreferrer"
            aria-label={`Open issue #${task.issue_number} on GitHub`}
            onPointerDown={(e) => e.stopPropagation()}
          >
            #{task.issue_number}
          </a>
          {task.issue_labels?.map((label) => (
            <span key={label} style={{ background: '#8883', borderRadius: 4, padding: '0 0.35rem' }}>
              {label}
            </span>
          ))}
        </div>
      )}
    </li>
  )
}

function NewTask(props: {
  projectId: number
  column: ColumnName
  onDone: () => void
  onWipRefused: (swap: PendingSwap) => void
}) {
  const create = useCreateTask(props.projectId)
  const [title, setTitle] = useState('')
  const [body, setBody] = useState('')

  function submit(event: FormEvent) {
    event.preventDefault()
    const vars = { title, body: body.trim() === '' ? null : body, column: props.column }
    create.mutate(vars, {
      onSuccess: props.onDone,
      onError: (error) => {
        const nowTasks = wipRefusal(error)
        if (nowTasks) {
          props.onWipRefused({
            nowTasks,
            retry: (swap) => create.mutate({ ...vars, ...swap }, { onSuccess: props.onDone }),
          })
        }
      },
    })
  }

  return (
    <form onSubmit={submit} style={{ display: 'grid', gap: 6 }}>
      <input
        aria-label="Title"
        placeholder="Title"
        value={title}
        onChange={(e) => setTitle(e.target.value)}
        required
        autoFocus
      />
      <textarea
        aria-label="Body (markdown)"
        placeholder="Body (markdown, optional)"
        value={body}
        onChange={(e) => setBody(e.target.value)}
        rows={3}
      />
      {create.error && !wipRefusal(create.error) && (
        <p role="alert" style={{ color: 'crimson', margin: 0 }}>
          {create.error.message}
        </p>
      )}
      <div style={{ display: 'flex', gap: 6 }}>
        <button type="submit" disabled={create.isPending}>
          Add
        </button>
        <button type="button" onClick={props.onDone}>
          Cancel
        </button>
      </div>
    </form>
  )
}
