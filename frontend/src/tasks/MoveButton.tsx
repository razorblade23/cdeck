import { useState } from 'react'
import { IconButton } from '../IconButton'
import { COLUMNS, type ColumnName, type Task } from './api'

/** What a Card or panel needs to offer **Move**. */
export type Moving = {
  /** While a move is under way; no other can be asked for meanwhile. */
  pending: boolean
  /** Move the Task to the bottom of `column`. */
  onMove: (task: Task, column: ColumnName) => void
}

// Big enough to tap, on a Card and in the Task panel alike.
const TAPPABLE = { minHeight: '2.75rem', minWidth: '2.75rem', fontSize: '1rem' }

/**
 * The phone layout's way to change a Task's Column: **Move** shows the four Columns, and picking
 * one moves the Task there. The one it is in can't be picked.
 */
export function MoveButton({
  task,
  moving,
  icon,
}: {
  task: Task
  moving: Moving
  /** As an icon in a Card's action bar, the Columns opening under it. */
  icon?: boolean
}) {
  const [open, setOpen] = useState(false)
  const columns = open && (
    <div role="group" aria-label="Move to" className={icon ? 'card-expand move-to' : 'move-to'}>
      {COLUMNS.map((column) => (
        <button
          key={column.name}
          type="button"
          aria-current={column.name === task.column || undefined}
          disabled={moving.pending || column.name === task.column}
          onClick={() => {
            setOpen(false)
            moving.onMove(task, column.name)
          }}
          style={TAPPABLE}
        >
          {column.label}
        </button>
      ))}
    </div>
  )
  if (icon) {
    return (
      <>
        <IconButton
          icon="move"
          label="Move"
          expanded={open}
          disabled={moving.pending}
          onClick={() => setOpen(!open)}
        />
        {columns}
      </>
    )
  }
  return (
    <div style={{ display: 'grid', justifyItems: 'start', gap: '0.5rem' }}>
      <button
        type="button"
        aria-expanded={open}
        disabled={moving.pending}
        onClick={() => setOpen(!open)}
        style={TAPPABLE}
      >
        Move
      </button>
      {columns}
    </div>
  )
}
