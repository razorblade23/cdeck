import { useState } from 'react'
import { useCreateTask, useParentChoices, useSetParent, type Task } from './api'
import { unblockedFirst } from './blockers'
import { parentNotes, placeName } from './parentCard'
import { BlockedMarker } from './StateMarkers'
import { taskNumber } from './taskNumber'

type Props = {
  task: Task
  /** Open another Task in this panel. */
  onOpen: (taskId: number) => void
}

/**
 * The Task panel's place in the tree: a choice of parent, and the Task's Child Tasks with their
 * Column, those that are Blocked marked, with a field to add one. The path above the Task is `TaskPath`.
 * The same in the phone layout, where it wraps.
 */
export function ChildTasksSection({ task, onOpen }: Props) {
  const setParent = useSetParent(task.id)
  const create = useCreateTask(task.project_id)
  const [title, setTitle] = useState('')
  // Every open Task of the Project it may go under, the Child Tasks that have no Card included.
  const choices = useParentChoices(task.id).data ?? []
  const parentId = task.parent_id ?? null
  const notes = parentNotes(task)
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
      <label style={{ display: 'grid', gap: '0.2rem' }}>
        <span className="panel-heading">Parent Task</span>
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
              {taskNumber(parentId)} {task.parent_title}
            </option>
          )}
          {choices.map((choice) => (
            <option key={choice.id} value={choice.id}>
              {taskNumber(choice.id)} {choice.title}
            </option>
          ))}
        </select>
      </label>
      <h3 className="panel-heading">Child Tasks</h3>
      {notes.map((note) => (
        <small key={note.kind} role="status">
          {note.text}
        </small>
      ))}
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
              <small className="child-place">
                {task.blocked_child_ids.includes(child.id) && <BlockedMarker />}
                {placeName({ column: child.column, parent_id: task.id })}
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
