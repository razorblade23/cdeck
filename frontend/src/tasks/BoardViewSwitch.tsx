import { useBoard } from './api'

/** What the Board shows: its Columns of Cards, or the map of the Blocked Tasks. */
export type BoardView = 'cards' | 'blocked'

/**
 * Switches the Board between its Cards and its Blocked view, which carries the number of Blocked
 * Tasks, none at zero. Which is chosen is kept by the caller, per Project, and is not stored.
 */
export function BoardViewSwitch(props: {
  projectId: number
  /** Whether the Label filter is on, so that the board is read as the Board itself reads it. */
  filtering: boolean
  view: BoardView
  onChange: (view: BoardView) => void
}) {
  const blocked = useBoard(props.projectId, false, props.filtering).data?.blocked_total
  const button = (view: BoardView, label: string, count?: number) => (
    <button
      type="button"
      aria-pressed={props.view === view}
      onClick={() => props.onChange(view)}
    >
      {label}
      {!!count && (
        <>
          {' '}
          <span className="column-count">{count}</span>
        </>
      )}
    </button>
  )
  return (
    <div className="tab-bar segmented board-view" role="group" aria-label="View">
      {button('cards', 'Cards')}
      {button('blocked', 'Blocked', blocked)}
    </div>
  )
}
