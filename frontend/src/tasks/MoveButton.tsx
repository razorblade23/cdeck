import { useRef, useState } from 'react'
import { Icon } from '../icons'
import { COLUMNS, type BoardColumnName, type Task } from './api'
import { CardMenu } from './CardMenu'
import { movableColumns } from './moveColumns'

/** What a Card or panel needs to offer **Move**. */
export type Moving = {
  /** While a move is under way; no other can be asked for meanwhile. */
  pending: boolean
  /** Move the Task to the bottom of `column`. */
  onMove: (task: Task, column: BoardColumnName) => void
}

/**
 * The Task panel's way to change a Task's Column, at every width: **Move** shows the four Columns,
 * and picking one moves the Task there. The one it is in is ticked and can't be picked. It is part
 * of the row of controls it is put in, and its Columns open under that whole row.
 *
 * Keyboard focus ends on **Move** after a pick or Escape. **Move** and the Columns are marked
 * `aria-disabled` while a move is pending, not `disabled`, so that focus can rest on **Move**.
 */
export function MoveButton({ task, moving }: { task: Task; moving: Moving }) {
  const [open, setOpen] = useState(false)
  const move = useRef<HTMLButtonElement>(null)
  const names = movableColumns(task)
  const offered = COLUMNS.filter((c) => names.includes(c.name))
  return (
    <div
      className="move-in-row"
      // Escape is **Move**'s only while the focus is on it or its Columns.
      onKeyDown={(e) => {
        if (e.key !== 'Escape' || !open) return
        e.stopPropagation() // so that it doesn't close the Task too
        setOpen(false)
        move.current?.focus()
      }}
    >
      <button
        ref={move}
        type="button"
        aria-expanded={open}
        aria-disabled={moving.pending || undefined}
        onClick={() => {
          if (!moving.pending) setOpen(!open)
        }}
      >
        <Icon name="move" />
        Move
      </button>
      {open && (
        <div role="group" aria-label="Move to" className="move-to">
          {offered.map((column) => {
            const here = column.name === task.column
            return (
              <button
                key={column.name}
                type="button"
                aria-current={here || undefined}
                aria-disabled={moving.pending || here || undefined}
                onClick={() => {
                  if (moving.pending || here) return
                  setOpen(false)
                  // Before the move, so that a dialog it opens takes the focus after this.
                  move.current?.focus()
                  moving.onMove(task, column.name)
                }}
              >
                {here && <Icon name="check" />}
                {column.label}
              </button>
            )
          })}
        </div>
      )}
    </div>
  )
}

/** **Move** in a Card's action bar: a menu of the Columns, which closes on a pick. */
export function MoveMenu({ task, moving }: { task: Task; moving: Moving }) {
  return (
    <CardMenu
      icon="move"
      label="Move"
      name="Move to"
      className="move-menu"
      disabled={moving.pending}
    >
      {(close) =>
        COLUMNS.map((column) => {
          const here = column.name === task.column
          return (
            <button
              key={column.name}
              type="button"
              className="card-menu-row"
              aria-current={here || undefined}
              disabled={moving.pending || here}
              onClick={() => {
                close()
                moving.onMove(task, column.name)
              }}
            >
              <span>{column.label}</span>
              {here && <Icon name="check" />}
            </button>
          )
        })
      }
    </CardMenu>
  )
}
