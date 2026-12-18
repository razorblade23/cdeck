import { useId, useState } from 'react'
import { useDialogProps } from '../dialogProps'
import { openRun, useBackToClose } from '../navigation'
import { taskNumber } from '../tasks/taskNumber'
import { noteByWhom } from '../tasks/timeline'
import { useBeginRunChildren, useRunChildrenPlan } from './api'
import { closeRunChildren, useRunChildrenTarget, type RunChildrenTarget } from './overlays'
import {
  buildsOn,
  canBegin,
  chosenWorkflow,
  leftOutLine,
  mergeChoice,
  mergeRefused,
  planChanged,
  planSummary,
  type PlannedChild,
} from './runChildren'

/** The Run children dialog of the Parent Task that opened it, if one is open. */
export function RunChildrenHost() {
  const target = useRunChildrenTarget()
  if (!target) return null
  return <RunChildrenDialog key={target.taskId} target={target} />
}

/**
 * The Child Tasks that **Run children** would carry out, in order, with their text, what each
 * builds on and the ones left out and why; the Workflow to choose from; then **Run children**.
 * What is shown is exactly what is approved: if any of it changes first, nothing begins and the
 * plan is read again.
 */
function RunChildrenDialog({ target }: { target: RunChildrenTarget }) {
  const dialogProps = useDialogProps('10%')
  useBackToClose(closeRunChildren)
  const plan = useRunChildrenPlan(target.taskId)
  const begin = useBeginRunChildren(target.taskId)
  const [picked, setPicked] = useState<string | null>(null)
  // Never remembered: the host remounts the dialog for each opening, so it starts unticked.
  const [mergeTicked, setMergeTicked] = useState(false)
  const [resolveConflicts, setResolveConflicts] = useState(false)
  const resolveNote = useId()
  const found = plan.data
  const workflow = found ? chosenWorkflow(found, picked) : null
  const changed = planChanged(begin.error)
  const merge = mergeChoice(found, mergeTicked)

  function submit() {
    if (!found || workflow === null) return
    begin.mutate(
      { workflowId: workflow, digest: found.digest, merge: merge.checked, resolveConflicts },
      {
        onSuccess: (run) => {
          closeRunChildren()
          openRun(run.id)
        },
        // What was shown is no longer so: read it again, and show it before anything begins.
        onError: (error) => {
          if (planChanged(error) || mergeRefused(error)) void plan.refetch()
        },
      },
    )
  }

  return (
    <dialog
      open
      aria-label="Run children"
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
        <h2 className="run-heading">Run the children of “{target.taskTitle}”</h2>
        {plan.isPending && <p>Reading…</p>}
        {plan.error && <p role="alert">{plan.error.message}</p>}
        {changed && (
          <p role="alert">
            The Child Tasks changed since you were shown them, so nothing was started. Here they are
            now.
          </p>
        )}
        {found && (
          <>
            {found.refusal && <p role="alert">{found.refusal.message}</p>}
            {found.children.length > 0 && (
              <section aria-label="Child Tasks to carry out" className="run-stack">
                <h3 className="run-heading">To carry out, in this order</h3>
                <p className="muted">
                  {planSummary(found)} You approve the text below exactly as it is shown; what is
                  added or changed afterwards is not in the Run.
                </p>
                <p className="muted">
                  {merge.checked
                    ? 'The work is combined on the Parent Task’s branch and merged into the default branch when all children are done.'
                    : 'The work is combined on the Parent Task’s branch, for you to review as one Pull request.'}
                </p>
                <ol className="run-outline">
                  {found.children.map((child) => (
                    <ChildItem key={child.task_id} child={child} />
                  ))}
                </ol>
              </section>
            )}
            {found.left_out.length > 0 && (
              <section aria-label="Left out" className="run-stack">
                <h3 className="run-heading">Left out</h3>
                <ul className="run-outline">
                  {found.left_out.map((item) => (
                    <li key={item.task_id}>{leftOutLine(item)}</li>
                  ))}
                </ul>
              </section>
            )}
            {found.workflows.length > 0 && (
              <label className="run-stack">
                <span className="panel-heading">Workflow for every Child Task</span>
                <select
                  aria-label="Workflow"
                  value={workflow ?? ''}
                  disabled={begin.isPending}
                  onChange={(e) => setPicked(e.target.value)}
                >
                  {found.workflows.map((w) => (
                    <option key={w.id} value={w.id}>
                      {w.name}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {found.children.length > 0 && (
              <div className="run-stack">
                <label className="side-panel-check">
                  <input
                    type="checkbox"
                    checked={merge.checked}
                    disabled={!merge.available || begin.isPending}
                    aria-describedby={merge.reason ? 'merge-reason' : undefined}
                    onChange={(e) => setMergeTicked(e.target.checked)}
                  />
                  Merge when all children are done
                </label>
                {merge.reason && (
                  <p id="merge-reason" className="muted">
                    {merge.reason}
                  </p>
                )}
              </div>
            )}
            <div className="run-stack">
              <label className="side-panel-check">
                <input
                  type="checkbox"
                  checked={resolveConflicts}
                  disabled={begin.isPending}
                  aria-describedby={resolveNote}
                  onChange={(e) => setResolveConflicts(e.target.checked)}
                />
                Let an Agent resolve conflicts
              </label>
              <small id={resolveNote} className="muted">
                If combining the children’s branches meets a Conflict, an Agent edits the files, and
                a Gate then follows where you keep or refuse what it made. The Agent has no network
                and may be unable to run tests. Left unticked, a Conflict fails the Run.
              </small>
            </div>
          </>
        )}
        {begin.error && !changed && <p role="alert">{begin.error.message}</p>}
        <div className="run-row">
          <button
            type="submit"
            data-variant="primary"
            disabled={!canBegin(found, workflow) || begin.isPending}
            autoFocus
          >
            Run children
          </button>
          <button type="button" onClick={closeRunChildren}>
            Cancel
          </button>
        </div>
      </form>
    </dialog>
  )
}

function ChildItem({ child }: { child: PlannedChild }) {
  const on = buildsOn(child)
  return (
    <li>
      <details>
        <summary>
          <strong>
            {taskNumber(child.task_id)} {child.title}
          </strong>
          {on && <small className="muted"> {on}</small>}
        </summary>
        <div className="run-stack">
          <pre className="run-plain" aria-label="Body">
            {child.body || '(no body)'}
          </pre>
          {child.notes.map((note, index) => (
            <figure key={`note-${index}`} className="run-comment" aria-label="Note">
              <figcaption>Note by {noteByWhom(note)}</figcaption>
              <pre className="run-plain">{note.text}</pre>
            </figure>
          ))}
          {child.comments.map((comment, index) => (
            <figure key={index} className="run-comment" aria-label="Comment">
              <figcaption>{comment.author ?? 'unknown author'}</figcaption>
              <pre className="run-plain">{comment.text}</pre>
            </figure>
          ))}
        </div>
      </details>
    </li>
  )
}
