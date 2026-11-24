import { useState, type FormEvent } from 'react'
import { COLUMNS, useBoard, useCreateTask, type ColumnName, type Task } from './api'
import { TaskPanel } from './TaskPanel'

export function Board({ projectId }: { projectId: number }) {
  const board = useBoard(projectId)
  const [openTaskId, setOpenTaskId] = useState<number | null>(null)

  if (board.isPending) return <p>Loading…</p>
  if (board.isError) return <p role="alert">Could not load the board.</p>

  const openTask = COLUMNS.flatMap((c) => board.data[c.name]).find((t) => t.id === openTaskId)

  return (
    <div style={{ display: 'flex', gap: '1rem', alignItems: 'flex-start' }}>
      {COLUMNS.map((column) => (
        <Column
          key={column.name}
          projectId={projectId}
          name={column.name}
          label={column.label}
          tasks={board.data[column.name]}
          onOpen={setOpenTaskId}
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
  )
}

function Column(props: {
  projectId: number
  name: ColumnName
  label: string
  tasks: Task[]
  onOpen: (id: number) => void
}) {
  const [adding, setAdding] = useState(false)
  return (
    <section
      aria-label={props.label}
      style={{ flex: 1, minWidth: 0, background: '#8881', borderRadius: 6, padding: '0.5rem' }}
    >
      <header style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <h2 style={{ fontSize: '1rem', margin: 0 }}>{props.label}</h2>
        <button aria-label={`Add task to ${props.label}`} onClick={() => setAdding(true)}>
          +
        </button>
      </header>
      <ul style={{ listStyle: 'none', padding: 0, margin: '0.5rem 0', display: 'grid', gap: 6 }}>
        {props.tasks.map((task) => (
          <li key={task.id}>
            <button
              onClick={() => props.onOpen(task.id)}
              style={{ width: '100%', textAlign: 'left', padding: '0.5rem' }}
            >
              {task.title}
            </button>
          </li>
        ))}
      </ul>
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
