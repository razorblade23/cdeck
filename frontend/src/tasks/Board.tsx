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
  useBoard,
  useCreateTask,
  useMoveTask,
  type ColumnName,
  type Task,
} from './api'
import { TaskPanel } from './TaskPanel'

export function Board({ projectId }: { projectId: number }) {
  const [allDone, setAllDone] = useState(false)
  const board = useBoard(projectId, allDone)
  const [openTaskId, setOpenTaskId] = useState<number | null>(null)
  const move = useMoveTask(projectId, allDone)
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
    move.mutate({ taskId, column, position })
  }

  if (board.isPending) return <p>Loading…</p>
  if (board.isError) return <p role="alert">Could not load the board.</p>

  const openTask = COLUMNS.flatMap((c) => board.data[c.name]).find((t) => t.id === openTaskId)

  return (
    <>
    {move.isError && (
      <p role="alert" style={{ color: 'crimson' }}>
        Could not move the task: {move.error.message}
      </p>
    )}
    <DndContext sensors={sensors} collisionDetection={closestCorners} onDragEnd={onDragEnd}>
    <div style={{ display: 'flex', gap: '1rem', alignItems: 'flex-start' }}>
      {COLUMNS.map((column) => (
        <Column
          key={column.name}
          projectId={projectId}
          name={column.name}
          label={column.label}
          tasks={board.data[column.name]}
          onOpen={setOpenTaskId}
          allDone={allDone}
          onToggleAllDone={() => setAllDone((value) => !value)}
        />
      ))}
      {openTask && (
        <TaskPanel
          key={openTask.id}
          projectId={projectId}
          task={openTask}
          onClose={() => setOpenTaskId(null)}
        />
      )}
    </div>
    </DndContext>
    </>
  )
}

function Column(props: {
  projectId: number
  name: ColumnName
  label: string
  tasks: Task[]
  onOpen: (id: number) => void
  allDone: boolean
  onToggleAllDone: () => void
}) {
  const [adding, setAdding] = useState(false)
  const { setNodeRef } = useDroppable({ id: `column-${props.name}` })
  return (
    <section
      ref={setNodeRef}
      aria-label={props.label}
      style={{ flex: 1, minWidth: 0, background: '#8881', borderRadius: 6, padding: '0.5rem' }}
    >
      <header style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <h2 style={{ fontSize: '1rem', margin: 0 }}>{props.label}</h2>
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
            <SortableCard key={task.id} task={task} onOpen={props.onOpen} />
          ))}
        </ul>
      </SortableContext>
      {adding && (
        <NewTask
          projectId={props.projectId}
          column={props.name}
          onDone={() => setAdding(false)}
        />
      )}
    </section>
  )
}

function SortableCard({ task, onOpen }: { task: Task; onOpen: (id: number) => void }) {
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
      }}
      {...attributes}
      {...listeners}
    >
      <button
        onClick={() => onOpen(task.id)}
        style={{ width: '100%', textAlign: 'left', padding: '0.5rem' }}
      >
        {task.title}
      </button>
    </li>
  )
}

function NewTask(props: { projectId: number; column: ColumnName; onDone: () => void }) {
  const create = useCreateTask(props.projectId)
  const [title, setTitle] = useState('')
  const [body, setBody] = useState('')

  function submit(event: FormEvent) {
    event.preventDefault()
    create.mutate(
      { title, body: body.trim() === '' ? null : body, column: props.column },
      { onSuccess: props.onDone },
    )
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
      {create.error && (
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
