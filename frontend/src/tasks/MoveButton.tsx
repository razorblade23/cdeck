import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { IconButton } from '../IconButton'
import { Icon } from '../icons'
import { LAYERS } from '../layers'
import { COLUMNS, type ColumnName, type Task } from './api'

/** What a Card or panel needs to offer **Move**. */
export type Moving = {
  /** While a move is under way; no other can be asked for meanwhile. */
  pending: boolean
  /** Move the Task to the bottom of `column`. */
  onMove: (task: Task, column: ColumnName) => void
}

// Big enough to tap, in the Task panel.
const TAPPABLE = { minHeight: '2.75rem', minWidth: '2.75rem', fontSize: '1rem' }

// The room kept between the menu and the window's edges, in px.
const MENU_MARGIN = 8
// What the phone layout's bottom tabs cover at the foot of the window, in px.
const BOTTOM_TABS = 80

/**
 * The phone layout's way to change a Task's Column: **Move** shows the four Columns, and picking
 * one moves the Task there. The one it is in is ticked and can't be picked.
 */
export function MoveButton({
  task,
  moving,
  icon,
}: {
  task: Task
  moving: Moving
  /** As an icon in a Card's action bar, the Columns in a menu over the Cards below. */
  icon?: boolean
}) {
  const [open, setOpen] = useState(false)
  if (icon) return <MoveMenu task={task} moving={moving} open={open} setOpen={setOpen} />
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
      {open && (
        <div role="group" aria-label="Move to" className="move-to">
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
