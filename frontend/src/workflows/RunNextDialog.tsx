import { useState } from 'react'
import { useDialogProps } from '../dialogProps'
import { useBackToClose } from '../navigation'
import { taskNumber } from '../tasks/taskNumber'
import { useBeginRunNext, useRunNextPlan } from './api'
import { closeRunNext, useRunNextTarget, type RunNextTarget } from './overlays'
import {
  failureLine,
  GATES_WAIT,
  leftOutLine,
  planChanged,
  planSummary,
  runLabel,
  tickedIds,
  waitLine,
  workflowLine,
  type RunNextBegun,
} from './runNext'

/** The Run Next dialog of the Project that opened it, if one is open. */
export function RunNextHost() {
  const target = useRunNextTarget()
  if (!target) return null
  return <RunNextDialog key={target.projectId} target={target} />
}

/**
 * The Tasks of Next that **▷ Run Next** would Dispatch, in Card order, each with the Workflow its
 * own `▷ Run` would begin and a tick; the ones left out and why; then **Run n Tasks**. What is
 * shown is what is approved: if any of it changes first, nothing begins and the list is read again.
 */
function RunNextDialog({ target }: { target: RunNextTarget }) {
  const dialogProps = useDialogProps('10%')
  useBackToClose(closeRunNext)
  const plan = useRunNextPlan(target.projectId)
  const begin = useBeginRunNext(target.projectId)
  // Every listed Task starts ticked, one that appears on a new list included.
  const [unticked, setUnticked] = useState<ReadonlySet<number>>(new Set())
  const [partial, setPartial] = useState<RunNextBegun | null>(null)
  const found = plan.data
  const ids = tickedIds(found, unticked)
  const changed = planChanged(begin.error)
  const failure = partial ? failureLine(partial) : null

  function toggle(taskId: number, ticked: boolean) {
    const next = new Set(unticked)
    if (ticked) next.delete(taskId)
    else next.add(taskId)
    setUnticked(next)
  }

  function submit() {
    if (!found || ids.length === 0) return
    setPartial(null)
    begin.mutate(
      { taskIds: ids, digest: found.digest },
      {
        onSuccess: (begun) => {
          if (begun.failed === null) {
            closeRunNext()
            return
          }
          // The Runs begun stay; show where it stopped, over the list as it is now.
          setPartial(begun)
          void plan.refetch()
        },
        // What was shown is no longer so: read it again, and show it before anything begins.
        onError: (error) => {
          if (planChanged(error)) void plan.refetch()
        },
      },
    )
  }

  return (
    <dialog
      open
      aria-label="Run Next"
      {...dialogProps}
      style={{
        ...dialogProps.style,
        ...(dialogProps.className === undefined && {
          width: 'min(40rem, calc(100% - 1rem))',
          maxHeight: 'calc(100% - 2rem)',
          overflowY: 'auto',
        }),
      }}
    >
      <form
        onSubmit={(e) => {
          e.preventDefault()
          submit()
        }}
        className="run-stack"
      >
        <h2 className="run-heading">Run the Tasks in Next</h2>
        {plan.isPending && <p>Reading…</p>}
        {plan.error && <p role="alert">{plan.error.message}</p>}
        {changed && (
          <p role="alert">
            Next or its Tasks changed since you were shown them, so nothing was started. Here they
            are now.
          </p>
        )}
        {failure && <p role="alert">{failure}</p>}
        {found && (
          <>
            {found.tasks.length > 0 ? (
              <section aria-label="Tasks to run" className="run-stack">
                <p className="muted">{planSummary(found)}</p>
                <ul className="run-outline">
                  {found.tasks.map((task) => {
                    const waits = waitLine(task)
                    return (
                      <li key={task.task_id}>
                        <label className="side-panel-check">
                          <input
                            type="checkbox"
                            checked={!unticked.has(task.task_id)}
                            disabled={begin.isPending}
                            onChange={(e) => toggle(task.task_id, e.target.checked)}
                          />
                          <span>
                            <strong>
                              {taskNumber(task.task_number)} {task.title}
                            </strong>
                            <small className="muted"> {workflowLine(task)}</small>
                            {waits && <small className="muted"> · {waits}</small>}
                          </span>
                        </label>
                      </li>
                    )
                  })}
                </ul>
                <p className="muted">{GATES_WAIT}</p>
              </section>
            ) : (
              <p className="muted">No Task in Next can be run.</p>
            )}
            {found.left_out.length > 0 && (
              <section aria-label="Left out" className="run-stack">
                <h3 className="run-heading">Left out</h3>
                <ul className="run-outline muted">
                  {found.left_out.map((item) => (
                    <li key={item.task_id}>{leftOutLine(item)}</li>
                  ))}
                </ul>
              </section>
            )}
          </>
        )}
        {begin.error && !changed && <p role="alert">{begin.error.message}</p>}
        <div className="run-row">
          <button
            type="submit"
            data-variant="primary"
            disabled={ids.length === 0 || begin.isPending}
            autoFocus
          >
            {begin.isPending ? 'Starting…' : runLabel(ids.length)}
          </button>
          <button type="button" onClick={closeRunNext}>
            Cancel
          </button>
        </div>
      </form>
    </dialog>
  )
}
