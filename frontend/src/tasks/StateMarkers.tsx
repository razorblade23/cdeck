import { Fragment } from 'react'
import type { ChildStateCount } from '../desk/deskView'
import { Icon } from '../icons'
import type { Task } from './api'
import { blockedLine } from './blockers'
import { claimLine } from './claims'
import { runStateCounts, progressShare, progressText, progressWords } from './childTasks'
import { insideMarkers } from './parentCard'

/**
 * The mark of a Blocked Task in the panel and in a list of Child Tasks, which is no Label: an icon,
 * and its own colour. A Card has the lock alone, beside its title, and so does the row of a Child
 * Task (`iconOnly`), where the word is its name and tooltip.
 */
export function BlockedMarker({ title, iconOnly = false }: { title?: string; iconOnly?: boolean }) {
  if (iconOnly) {
    return (
      <span className="state-marker child-blocked" title={title ?? 'Blocked'}>
        <Icon name="lock" />
        <span className="sr-only">Blocked</span>
      </span>
    )
  }
  return (
    <span className="state-marker state-blocked" data-blocked title={title}>
      <Icon name="lock" />
      Blocked
    </span>
  )
}

/** The latest Runs of a Parent Task's open Child Tasks by state, `2 Running · 7 Queued`, in their colours. */
export function RunStateCounts({ states }: { states: ChildStateCount[] }) {
  return (
    <span className="run-state-counts">
      {states.map((state, index) => (
        <Fragment key={state.label}>
          {/* The dot stays with the count before it, where the line wraps. */}
          {index > 0 && '\u00a0· '}
          <span className="desk-state" data-tone={state.tone}>
            {state.count} {state.label}
          </span>
        </Fragment>
      ))}
    </span>
  )
}

/**
 * A Task's state as one wrapping row of markers, on its Card and at the top of its panel: that it
 * is Blocked (in the panel only) or was freed by a dropped blocker, that another Session has Claimed
 * it, how far its Child Tasks are (or, while its Run is unfinished, their Runs), and what is going
 * on anywhere below it. Each says what it means in its tooltip. Nothing, not even the row, for a
 * Task with none of these. The same in the phone layout.
 */
export function StateMarkers({
  task,
  hideProgress = false,
  hideBlocked = false,
}: {
  task: Task
  /** Leaves out how far the Child Tasks are, where that is said elsewhere, as in the panel. */
  hideProgress?: boolean
  /** Leaves out that it is Blocked, which a Card says beside its title. Not that it was freed. */
  hideBlocked?: boolean
}) {
  const blocked = hideBlocked && task.blocked ? null : blockedLine(task)
  const claimed = claimLine(task)
  const progress = progressText(task)
  const inside = progress ? insideMarkers(task) : []
  const showProgress = progress !== null && !hideProgress
  const runs = runStateCounts(task)
  if (!blocked && !claimed && !showProgress && inside.length === 0) return null
  return (
    <div className="state-markers">
      {blocked && (
        task.blocked ? (
          <BlockedMarker title={blocked} />
        ) : (
          <span className="state-marker state-blocked" title={blocked}>
            <Icon name="unlock" />
            Free: blocker dropped
          </span>
        )
      )}
      {claimed && (
        <span className="state-marker" title={claimed}>
          <Icon name="terminal" />
          Claimed
        </span>
      )}
      {showProgress && (
        <span
          className="state-marker state-progress"
          title={`${runs ? 'The Runs of its open Child Tasks. ' : ''}${progress} Child Tasks are in Done`}
        >
          {runs ? (
            <RunStateCounts states={runs} />
          ) : (
            <>
              <span className="state-bar" aria-hidden="true">
                <span style={{ width: `${progressShare(task) * 100}%` }} />
              </span>
              {progressWords(task)}
            </>
          )}
        </span>
      )}
      {inside.map((marker) => (
        <span
          key={marker.kind}
          className="state-marker card-inside"
          data-kind={marker.kind}
          title={marker.meaning}
        >
          <Icon name={marker.icon} />
          {marker.count}
          <span className="sr-only">{marker.meaning}</span>
        </span>
      ))}
    </div>
  )
}
