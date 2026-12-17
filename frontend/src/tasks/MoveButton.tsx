import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { IconButton } from '../IconButton'
import { Icon } from '../icons'
import { LAYERS } from '../layers'
import { COLUMNS, type ColumnName, type Task } from './api'
import { movableColumns } from './moveColumns'

/** What a Card or panel needs to offer **Move**. */
export type Moving = {
  /** While a move is under way; no other can be asked for meanwhile. */
  pending: boolean
  /** Move the Task to the bottom of `column`. */
  onMove: (task: Task, column: ColumnName) => void
}

// Big enough to tap, in the Task panel of the phone layout.
const TAPPABLE = { minHeight: '2.75rem', minWidth: '2.75rem', fontSize: '1rem' }

// The room kept between the menu and the window's edges, in px.
const MENU_MARGIN = 8
// What the phone layout's bottom tabs cover at the foot of the window, in px.
const BOTTOM_TABS = 80

/**
 * The Task panel's way to change a Task's Column, at every width: **Move** shows the four Columns,
 * and picking one moves the Task there. The one it is in is ticked and can't be picked.
 *
 * Keyboard focus ends on **Move** after a pick or Escape. **Move** and the Columns are marked
 * `aria-disabled` while a move is pending, not `disabled`, so that focus can rest on **Move**.
 */
export function MoveButton({
  task,
  moving,
  icon,
  tappable,
}: {
  task: Task
  moving: Moving
  /** As an icon in a Card's action bar, the Columns in a menu over the Cards below. */
  icon?: boolean
  /** In the phone layout, big enough to tap; otherwise the size of the panel's other buttons. */
  tappable?: boolean
}) {
  const [open, setOpen] = useState(false)
  const move = useRef<HTMLButtonElement>(null)
  if (icon) return <MoveMenu task={task} moving={moving} open={open} setOpen={setOpen} />
  const size = tappable ? TAPPABLE : undefined
  const names = movableColumns(task)
  const offered = COLUMNS.filter((c) => names.includes(c.name))
  return (
    <div
      style={{ display: 'grid', justifyItems: 'start', gap: '0.5rem' }}
      // Escape is **Move**'s only while the focus is on it or its Columns.
      onKeyDown={(e) => {
        if (e.key !== 'Escape' || !open) return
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
        style={size}
      >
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
                style={size}
              >
                {column.label}
              </button>
            )
          })}
        </div>
      )}
    </div>
  )
}

/**
 * **Move** in a Card's action bar: a menu of the Columns that lies over the Cards below rather than
 * pushing them down. It closes on a pick, on Escape, or on a press anywhere else.
 */
function MoveMenu({
  task,
  moving,
  open,
  setOpen,
}: {
  task: Task
  moving: Moving
  open: boolean
  setOpen: (open: boolean) => void
}) {
  const root = useRef<HTMLSpanElement>(null)
  const menu = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    const onPress = (e: PointerEvent) => {
      if (!root.current?.contains(e.target as Node)) setOpen(false)
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return
      setOpen(false)
      root.current?.querySelector<HTMLElement>('.icon-button')?.focus()
    }
    window.addEventListener('pointerdown', onPress)
    window.addEventListener('keydown', onKey)
    return () => {
      window.removeEventListener('pointerdown', onPress)
      window.removeEventListener('keydown', onKey)
    }
  }, [open, setOpen])

  // Under the button and ending at its right edge; moved right to stay in the window, and above
  // the button where there is no room below it.
  useLayoutEffect(() => {
    const box = menu.current
    if (!open || !box) return
    box.style.right = '0px'
    box.style.top = 'calc(100% + 4px)'
    box.style.bottom = ''
    const rect = box.getBoundingClientRect()
    box.style.right = `${Math.min(0, rect.left - MENU_MARGIN)}px`
    if (rect.bottom > window.innerHeight - BOTTOM_TABS) {
      box.style.top = ''
      box.style.bottom = 'calc(100% + 4px)'
    }
    box.querySelector<HTMLElement>('button:not(:disabled)')?.focus({ preventScroll: true })
  }, [open])

  return (
    <span ref={root} className="move-menu-anchor">
      <IconButton
        icon="move"
        label="Move"
        expanded={open}
        disabled={moving.pending}
        onClick={() => setOpen(!open)}
      />
      {open && (
        <div
          ref={menu}
          role="group"
          aria-label="Move to"
          className="popover move-menu"
          style={{ zIndex: LAYERS.cardMenu }}
        >
          {COLUMNS.map((column) => {
            const here = column.name === task.column
            return (
              <button
                key={column.name}
                type="button"
                aria-current={here || undefined}
                disabled={moving.pending || here}
                onClick={() => {
                  setOpen(false)
                  moving.onMove(task, column.name)
                }}
              >
                <span>{column.label}</span>
                {here && <Icon name="check" />}
              </button>
            )
          })}
        </div>
      )}
    </span>
  )
}
