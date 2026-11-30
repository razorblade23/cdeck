import { useEffect, useRef, type ReactNode, type TouchEvent } from 'react'
import { isTextField } from '../shortcuts'
import type { SwapDestination } from './api'

/** A Column that has a tab: any but Now, which stays pinned above them. */
export type TabColumn = SwapDestination

// How far a finger must travel sideways to change tab, and how many times further than up or down,
// so that a scroll that drifts doesn't.
const SWIPE_MIN_PX = 50
const SWIPE_MIN_SLOPE = 1.5

/**
 * The phone layout's tabs: one for each Column but Now, with how many Tasks it holds, above the
 * Column shown. A tap on a tab selects it, and so does a swipe to it, left for the one after and
 * right for the one before. A touch that has picked up a Card is no swipe. `children` are those
 * Columns, of which the caller hides all but the selected one. Without `tabbed`, as in the wide
 * layout, the children are laid out as if this were not here, and they stay mounted when that
 * changes.
 */
export function ColumnTabs(props: {
  tabbed: boolean
  tabs: { name: TabColumn; label: string; count: number }[]
  selected: TabColumn
  onSelect: (name: TabColumn) => void
  /** Whether a Card is being dragged. */
  cardDragged: boolean
  children: ReactNode
}) {
  const swipe = useSwipe((step) => {
    const index = props.tabs.findIndex((t) => t.name === props.selected)
    const next = props.tabs[index + step]
    if (next) props.onSelect(next.name)
  }, props.cardDragged)

  return (
    <div
      {...(props.tabbed ? swipe : {})}
      style={
        props.tabbed
          ? // Tall enough to swipe on under a short Column. Sideways movement is left to the swipe.
            { minHeight: '50vh', touchAction: 'pan-y pinch-zoom' }
          : { display: 'contents' }
      }
    >
      {props.tabbed && (
        <div role="group" aria-label="Columns" style={{ display: 'flex', marginBottom: 8 }}>
          {props.tabs.map((tab) => {
            const selected = tab.name === props.selected
            return (
              <button
                key={tab.name}
                type="button"
                aria-pressed={selected}
                onClick={() => props.onSelect(tab.name)}
                style={{
                  flex: 1,
                  minWidth: 0,
                  minHeight: '2.75rem',
                  font: 'inherit',
                  fontWeight: selected ? 'bold' : 'normal',
                  color: 'inherit',
                  background: selected ? '#8882' : 'transparent',
                  border: 'none',
                  borderRadius: 0,
                  borderBottom: selected ? '3px solid' : '3px solid #8884',
                }}
              >
                {tab.label} ({tab.count})
              </button>
            )
          })}
        </div>
      )}
      {props.children}
    </div>
  )
}

/**
 * Touch handlers that call `onSwipe` for a one-finger swipe: with 1 for one to the left, onwards,
 * and -1 for one to the right, back. One that starts in a text field is that field's, and one
 * under way when `taken` becomes true is dropped, as something else has claimed it.
 */
function useSwipe(onSwipe: (step: 1 | -1) => void, taken: boolean) {
  const start = useRef<{ x: number; y: number } | null>(null)
  // Dropped here rather than checked as the finger lifts, by when the drag is already over.
  useEffect(() => {
    if (taken) start.current = null
  }, [taken])
  return {
    onTouchStart(event: TouchEvent) {
      const touch = event.touches[0]
      start.current =
        event.touches.length === 1 && !isTextField(event.target)
          ? { x: touch.clientX, y: touch.clientY }
          : null
    },
    onTouchEnd(event: TouchEvent) {
      const from = start.current
      start.current = null
      if (!from) return
      const touch = event.changedTouches[0]
      const dx = touch.clientX - from.x
      const dy = touch.clientY - from.y
      if (Math.abs(dx) < SWIPE_MIN_PX || Math.abs(dx) < SWIPE_MIN_SLOPE * Math.abs(dy)) return
      onSwipe(dx < 0 ? 1 : -1)
    },
    onTouchCancel() {
      start.current = null
    },
  }
}
