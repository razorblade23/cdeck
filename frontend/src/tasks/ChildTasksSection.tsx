import { useState } from 'react'
import { COLUMNS, useCreateTask, useSetParent, type Task } from './api'
import { unblockedFirst } from './blockers'
import { parentChoices, progressText } from './childTasks'
import { taskNumber } from './taskNumber'

type Props = {
  task: Task
  /** The Tasks of the Task's Project that the board lists, for choosing a parent among. */
  boardTasks: readonly Task[]
  /** Open another Task in this panel. */
  onOpen: (taskId: number) => void
}

const columnName = (name: Task['column']) => COLUMNS.find((c) => c.name === name)?.label ?? name

/**
 * The Task panel's place in the tree: the path of Tasks above it, each of which opens, a choice of
 * parent, and the Task's Child Tasks with their Column and how many are in Done, with a field to
 * add one. The same in the phone layout, where it wraps.
 */
export function ChildTasksSection({ task, boardTasks, onOpen }: Props) {
  const setParent = useSetParent(task.id)
  const create = useCreateTask(task.project_id)
  const [title, setTitle] = useState('')
  const progress = progressText(task)
  const choices = parentChoices(task, boardTasks)
  const titles = new Map(boardTasks.map((t) => [t.id, t.title]))
  const parentId = task.parent_id ?? null
  const error = setParent.error ?? create.error

  const add = (event: React.FormEvent) => {
    event.preventDefault()
    const trimmed = title.trim()
    if (!trimmed) return
    create.mutate(
      { title: trimmed, column: 'later', parent_id: task.id },
      { onSuccess: () => setTitle('') },
    )
  }

  return (
    <section aria-label="Child Tasks" style={{ display: 'grid', gap: '0.4rem' }}>
      {task.ancestor_ids.length > 0 && (
        <nav aria-label="Path" style={{ display: 'flex', flexWrap: 'wrap', gap: '0.25rem' }}>
          {task.ancestor_ids.map((id) => (
            <span key={id}>
              <button
                type="button"
                className="task-number"
                title={titles.get(id)}
                onClick={() => onOpen(id)}
              >
                {taskNumber(id)}
              </button>{' '}
              ›
            </span>
          ))}
          <span className="task-number">{taskNumber(task.id)}</span>
        </nav>
      )}
      <label style={{ display: 'grid', gap: '0.2rem' }}>
        <strong>Parent Task</strong>
        <select
          aria-label="Parent Task"
          value={task.parent_id ?? ''}
          disabled={setParent.isPending}
          onChange={(event) =>
            setParent.mutate(event.target.value === '' ? null : Number(event.target.value))
          }
        >
          <option value="">None</option>
          {parentId !== null && !choices.includes(parentId) && (
            <option value={parentId}>{taskNumber(parentId)}</option>
          )}
          {choices.map((id) => (
            <option key={id} value={id}>
              {taskNumber(id)} {titles.get(id)}
            </option>
          ))}
        </select>
      </label>
      <strong>Child Tasks{progress && ` · ${progress} in Done`}</strong>
      {task.children.length > 0 && (
        <ul
          style={{
            listStyle: 'none',
            margin: 0,
            padding: 0,
            display: 'grid',
            gap: '0.25rem',
          }}
        >
          {unblockedFirst(task.children, task.blocked_child_ids).map((child) => (
            <li key={child.id} style={{ display: 'flex', gap: '0.5rem', alignItems: 'baseline' }}>
              <button
                type="button"
                className="task-number"
                aria-label={`Open ${taskNumber(child.id)} ${child.title}`}
                onClick={() => onOpen(child.id)}
              >
                {taskNumber(child.id)}
              </button>
              <span style={{ flex: 1 }}>{child.title}</span>
              <small>
                {task.blocked_child_ids.includes(child.id) && 'Blocked · '}
                {columnName(child.column)}
              </small>
            </li>
          ))}
        </ul>
      )}
      <form onSubmit={add} style={{ display: 'flex', gap: '0.3rem' }}>
        <input
          aria-label="New Child Task"
          placeholder="Add a Child Task"
          value={title}
          onChange={(event) => setTitle(event.target.value)}
          style={{ flex: 1 }}
        />
        <button type="submit" disabled={create.isPending || !title.trim()}>
          Add
        </button>
      </form>
      {error && <small role="alert">{error.message}</small>}
    </section>
  )
}
