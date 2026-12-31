import { useState } from 'react'
import { useBoard, type CardTask } from './api'
import { COLUMN_NAMES } from './columns'
import { hasLabel } from './labels'
import { labelsInUse, toggleLabel } from './labelFilter'

/**
 * The Board's Label filter: one button by the heading that opens the Labels in use on the Project,
 * to choose among. A Task must have every Label chosen. Which are chosen is kept by the caller,
 * per Project, and is not stored.
 */
export function LabelFilter(props: {
  projectId: number
  chosen: string[]
  onChange: (chosen: string[]) => void
}) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <button
        type="button"
        aria-expanded={open}
        data-active={props.chosen.length > 0 || undefined}
        onClick={() => setOpen((value) => !value)}
      >
        Labels{props.chosen.length > 0 && ` (${props.chosen.length})`}
      </button>
      {open && <LabelChoices {...props} />}
    </>
  )
}

/** Mounted only while open, so the board is read with its Child Tasks only then. */
function LabelChoices({
  projectId,
  chosen,
  onChange,
}: {
  projectId: number
  chosen: string[]
  onChange: (chosen: string[]) => void
}) {
  const board = useBoard(projectId, false, true)
  const tasks: CardTask[] = board.data
    ? [...COLUMN_NAMES.flatMap((name) => board.data[name]), ...board.data.intake]
    : []
  // A Label chosen stays on offer even when no Task in view has it any more.
  const inUse = labelsInUse(tasks, projectId)
  const names = [...inUse, ...chosen.filter((name) => !hasLabel(inUse.map((n) => ({ name: n })), name))]
  return (
    <div className="label-filter-panel" role="group" aria-label="Filter by Label">
      {board.isPending ? (
        <small>Loading…</small>
      ) : names.length === 0 ? (
        <small>No Task in this Project has a Label.</small>
      ) : (
        names.map((name) => (
          <button
            key={name.toLowerCase()}
            type="button"
            className="label-filter-chip"
            aria-pressed={hasLabel(chosen.map((n) => ({ name: n })), name)}
            onClick={() => onChange(toggleLabel(chosen, name))}
          >
            {name}
          </button>
        ))
      )}
      {chosen.length > 0 && (
        <button type="button" onClick={() => onChange([])}>
          Clear
        </button>
      )}
    </div>
  )
}

/**
 * Says the board is filtered, in both layouts, with the way to end it. The Blocked view keeps whole
 * `groups` of Tasks, so that no chain is cut.
 */
export function FilterNotice(props: { chosen: string[]; groups: boolean; onClear: () => void }) {
  return (
    <p className="board-filter-notice" role="status">
      <span>
        Filtered by {props.chosen.join(', ')}:{' '}
        {props.groups
          ? 'only groups with a Task that has every one of these Labels.'
          : 'only Tasks with every one of these Labels.'}
      </span>
      <button type="button" onClick={props.onClear}>
        Clear filter
      </button>
    </p>
  )
}
