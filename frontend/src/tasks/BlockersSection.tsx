import { useState } from 'react'
import { useBlockerChoices, useTaskBlockers, type Task } from './api'
import { placeName } from './parentCard'
import { taskNumber } from './taskNumber'

/**
 * The Task panel's blockers: what blocks the Task and what it blocks, each opening in the panel
 * (the state markers above it say that the Task is Blocked),
 * with a choice to add a blocker and a button to remove one. The same in the phone layout.
 */
export function BlockersSection({ task, onOpen }: { task: Task; onOpen: (taskId: number) => void }) {
  const { add, remove } = useTaskBlockers(task.id)
  const [chosen, setChosen] = useState('')
  const choices = useBlockerChoices(task.id).data ?? []
  // A Task chosen here may stop being offered, as when it moves to Done: then nothing is chosen.
  const choice = choices.some((c) => String(c.id) === chosen) ? chosen : ''
  const error = add.error ?? remove.error

  const open = (id: number, title: string) => (
    <button
      type="button"
      className="task-number"
      aria-label={`Open ${taskNumber(id)} ${title}`}
      onClick={() => onOpen(id)}
    >
      {taskNumber(id)}
    </button>
  )

  return (
    <section aria-label="Blockers" style={{ display: 'grid', gap: '0.4rem' }}>
      <h3 className="panel-heading">Blocked by</h3>
      {task.blocked_by.length > 0 && (
        <ul style={{ listStyle: 'none', margin: 0, padding: 0, display: 'grid', gap: '0.25rem' }}>
          {task.blocked_by.map((b) => (
            <li key={b.id} style={{ display: 'flex', gap: '0.5rem', alignItems: 'baseline' }}>
              {open(b.id, b.title)}
              <span style={{ flex: 1 }}>{b.title}</span>
              <small>
                {placeName(b)}
                {b.column === 'done' && b.wontfix && ' · wontfix'}
              </small>
              <button
                type="button"
                aria-label={`Remove blocker ${taskNumber(b.id)}`}
                disabled={remove.isPending}
                onClick={() => remove.mutate(b.id)}
              >
                Remove
              </button>
            </li>
          ))}
        </ul>
      )}
      <form
        onSubmit={(event) => {
          event.preventDefault()
          if (choice === '') return
          add.mutate(Number(choice), { onSuccess: () => setChosen('') })
        }}
        style={{ display: 'flex', gap: '0.3rem' }}
      >
        <select
          aria-label="New blocker"
          value={choice}
          onChange={(event) => setChosen(event.target.value)}
          style={{ flex: 1, minWidth: 0 }}
        >
          <option value="">Add a blocker</option>
          {choices.map((c) => (
            <option key={c.id} value={c.id}>
              {taskNumber(c.id)} {c.title}
            </option>
          ))}
        </select>
        <button type="submit" disabled={add.isPending || choice === ''}>
          Add
        </button>
      </form>
      {task.blocks.length > 0 && (
        <>
          <h3 className="panel-heading">Blocks</h3>
          <ul style={{ listStyle: 'none', margin: 0, padding: 0, display: 'grid', gap: '0.25rem' }}>
            {task.blocks.map((b) => (
              <li key={b.id} style={{ display: 'flex', gap: '0.5rem', alignItems: 'baseline' }}>
                {open(b.id, b.title)}
                <span style={{ flex: 1 }}>{b.title}</span>
                <small>{placeName(b)}</small>
              </li>
            ))}
          </ul>
        </>
      )}
      {error && <small role="alert">{error.message}</small>}
    </section>
  )
}
